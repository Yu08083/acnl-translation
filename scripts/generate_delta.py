import hashlib
import struct
import zlib

from generate_manifest import digest


HEADER = struct.Struct("<4sIQQ32s32s")
OPERATION = struct.Struct("<BII")
BLOCK = 16384


def generate_delta(base, target, output):
    positions = {}
    with base.open("rb") as file:
        for offset in range(0, base.stat().st_size, BLOCK):
            positions.setdefault(hashlib.sha256(file.read(BLOCK)).digest(), offset)
    output.parent.mkdir(parents=True, exist_ok=True)
    with target.open("rb") as source, output.open("wb") as patch:
        patch.write(HEADER.pack(b"ACDP", BLOCK, base.stat().st_size, target.stat().st_size,
                                bytes.fromhex(digest(base)), bytes.fromhex(digest(target))))
        while block := source.read(BLOCK):
            offset = positions.get(hashlib.sha256(block).digest())
            if offset is not None:
                patch.write(OPERATION.pack(0, offset, len(block)))
            else:
                compressed = zlib.compress(block, 9)
                patch.write(OPERATION.pack(1, len(compressed), len(block)))
                patch.write(compressed)


def apply_delta(base, patch, target, expected_sha256, expected_size):
    with base.open("rb") as source, patch.open("rb") as changes, target.open("wb") as result:
        header = changes.read(HEADER.size)
        if len(header) != HEADER.size:
            raise ValueError("Truncated delta header")
        magic, block_size, old_size, new_size, old_hash, new_hash = HEADER.unpack(header)
        if (magic != b"ACDP" or block_size != BLOCK or old_size != base.stat().st_size or new_size != expected_size
                or old_hash.hex() != digest(base) or new_hash.hex() != expected_sha256):
            raise ValueError("Delta base or target mismatch")
        remaining = new_size
        checksum = hashlib.sha256()
        while remaining:
            operation = changes.read(OPERATION.size)
            if len(operation) != OPERATION.size:
                raise ValueError("Truncated delta operation")
            kind, offset_or_size, length = OPERATION.unpack(operation)
            if length != min(BLOCK, remaining):
                raise ValueError("Invalid delta block length")
            if kind == 0 and offset_or_size + length <= old_size:
                source.seek(offset_or_size)
                data = source.read(length)
            elif kind == 1 and 0 < offset_or_size <= BLOCK + 1024:
                decompressor = zlib.decompressobj()
                compressed = changes.read(offset_or_size)
                data = decompressor.decompress(compressed, length + 1)
                if len(compressed) != offset_or_size or not decompressor.eof or decompressor.unused_data:
                    raise ValueError("Invalid compressed delta block")
            else:
                raise ValueError("Invalid delta operation")
            if len(data) != length:
                raise ValueError("Delta block size mismatch")
            result.write(data)
            checksum.update(data)
            remaining -= length
        if changes.read(1) or checksum.hexdigest() != expected_sha256:
            raise ValueError("Delta checksum mismatch")

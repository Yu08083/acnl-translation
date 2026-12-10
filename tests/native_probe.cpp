#include "acnl/dictionary.hpp"

#include <cassert>
#include <string_view>

int main(int argc, char** argv) {
    assert(argc == 3);
    char16_t wide[8]{};
    char utf8[64]{};
    const auto from_utf8 = acnl::utf8_to_utf16(u8"é😀", wide, 8);
    assert(from_utf8.status == acnl::Status::Translated && from_utf8.size == 3);
    const auto from_utf16 = acnl::utf16_to_utf8({wide, from_utf8.size}, utf8, sizeof(utf8));
    assert(from_utf16.status == acnl::Status::Translated && std::string_view(utf8) == u8"é😀");
    assert(acnl::utf8_to_utf16("\xC0\xAF", wide, 8).status == acnl::Status::InvalidText);
    const char16_t surrogate[] = {0xD800};
    assert(acnl::utf16_to_utf8({surrogate, 1}, utf8, sizeof(utf8)).status == acnl::Status::InvalidText);
    assert(acnl::utf8_to_utf16(u8"é😀", wide, 3).status == acnl::Status::BufferTooSmall);

    acnl::Dictionary base, entertainment;
    assert(base.open(argv[1]) && entertainment.open(argv[2]));
    acnl::Options options;
    options.fallback = &entertainment;
    assert(base.translate(u8"進撃の巨人のミカサ", utf8, sizeof(utf8), options) == acnl::Status::Translated);
    assert(std::string_view(utf8) == "Mikasa from Attack on Titan");
    assert(base.translate(u8"レム", utf8, sizeof(utf8), options) == acnl::Status::Unchanged);
    assert(base.translate(u8"リゼロのレム", utf8, sizeof(utf8), options) == acnl::Status::Translated);
    assert(std::string_view(utf8) == "Rem from Re:ZERO");
    assert(base.translate(u8"デスノートのレム", utf8, sizeof(utf8), options) == acnl::Status::Translated);
    assert(std::string_view(utf8) == "Rem the Shinigami from Death Note");
    assert(base.translate(u8"進撃の巨人のレム", utf8, sizeof(utf8), options) == acnl::Status::Unchanged);
    assert(base.translate(u8"進撃の巨人のアリス", utf8, sizeof(utf8), options) == acnl::Status::Unchanged);
    const acnl::Entity players[] = {{u8"アリス", "Alice", acnl::SlotType::Player}};
    options.entities = players;
    options.entity_count = 1;
    assert(base.translate(u8"アリスどこ？", utf8, sizeof(utf8), options) == acnl::Status::Translated);
    assert(std::string_view(utf8) == "Where's Alice?");
    assert(base.translate(u8"アリスどこ？", utf8, 4, options) == acnl::Status::BufferTooSmall);
    assert(!base.prime("not in dictionary"));
    assert(base.prime(u8"こん"));
    base.reset_metrics();
    assert(base.translate(u8"こん", utf8, sizeof(utf8)) == acnl::Status::Translated && base.metrics().key_hits == 1);
}

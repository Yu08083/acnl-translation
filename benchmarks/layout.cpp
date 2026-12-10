#include <algorithm>
#include <array>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <iostream>
#include <random>
#include <string_view>
#include <vector>

namespace {

using Clock = std::chrono::steady_clock;
constexpr auto absent = std::uint32_t(-1);

class Keys {
public:
    explicit Keys(unsigned count) : keys_(count) {
        for (unsigned index = 0; index < count; ++index) std::snprintf(keys_[index].data(), keys_[index].size(), "term%07u", index);
    }

    std::uint32_t size() const { return static_cast<std::uint32_t>(keys_.size()); }
    std::string_view at(std::uint32_t index) const { return {keys_[index].data(), 11}; }
    std::size_t bytes() const { return keys_.capacity() * sizeof(keys_[0]); }

private:
    std::vector<std::array<char, 12>> keys_;
};

class Sorted {
public:
    explicit Sorted(const Keys& keys) : keys_(keys) {}

    std::uint32_t find(std::string_view key) const {
        std::uint32_t low = 0, high = keys_.size();
        while (low < high) {
            auto middle = low + (high - low) / 2;
            if (keys_.at(middle) < key) low = middle + 1;
            else high = middle;
        }
        return low < keys_.size() && keys_.at(low) == key ? low : absent;
    }

    std::size_t bytes() const { return 0; }

private:
    const Keys& keys_;
};

class Hash {
public:
    explicit Hash(const Keys& keys) : keys_(keys) {
        std::size_t slots = 1;
        while (slots < keys.size() * 2U) slots *= 2;
        indexes_.resize(slots, absent);
        for (std::uint32_t index = 0; index < keys.size(); ++index) indexes_[bucket(keys.at(index))] = index;
    }

    std::uint32_t find(std::string_view key) const { return indexes_[bucket(key)]; }
    std::size_t bytes() const { return indexes_.capacity() * sizeof(indexes_[0]); }

private:
    std::size_t bucket(std::string_view key) const {
        std::uint32_t hash = 2166136261U;
        for (const auto byte : key) hash = (hash ^ static_cast<unsigned char>(byte)) * 16777619U;
        auto index = hash & (indexes_.size() - 1);
        while (indexes_[index] != absent && keys_.at(indexes_[index]) != key) index = (index + 1) & (indexes_.size() - 1);
        return index;
    }

    const Keys& keys_;
    std::vector<std::uint32_t> indexes_;
};

class Trie {
public:
    explicit Trie(const Keys& keys) {
        for (std::uint32_t index = 0; index < keys.size(); ++index) {
            std::uint32_t node = 0;
            for (const char byte : keys.at(index)) {
                auto child = branch(node, byte);
                if (child == absent) {
                    child = static_cast<std::uint32_t>(nodes_.size());
                    nodes_.push_back(Node{absent, nodes_[node].first, absent, byte});
                    nodes_[node].first = child;
                }
                node = child;
            }
            nodes_[node].value = index;
        }
    }

    std::uint32_t find(std::string_view key) const {
        std::uint32_t node = 0;
        for (const char byte : key) {
            node = branch(node, byte);
            if (node == absent) return absent;
        }
        return nodes_[node].value;
    }

    std::size_t bytes() const { return nodes_.capacity() * sizeof(Node); }

private:
    struct Node { std::uint32_t first = absent, sibling = absent, value = absent; char byte = 0; };

    std::uint32_t branch(std::uint32_t node, char byte) const {
        auto child = nodes_[node].first;
        while (child != absent && nodes_[child].byte != byte) child = nodes_[child].sibling;
        return child;
    }

    std::vector<Node> nodes_{1};
};

class Radix {
public:
    explicit Radix(const Keys& keys) : keys_(keys) { build(0, keys.size(), 0); }

    std::uint32_t find(std::string_view key) const {
        std::uint32_t node = 0;
        for (;;) {
            const auto item = nodes_[node];
            if (key.substr(0, item.length) != keys_.at(item.key).substr(item.offset, item.length)) return absent;
            key.remove_prefix(item.length);
            if (key.empty()) return item.value;
            node = item.first;
            while (node != absent && keys_.at(nodes_[node].key)[nodes_[node].offset] != key.front()) node = nodes_[node].sibling;
            if (node == absent) return absent;
        }
    }

    std::size_t bytes() const { return nodes_.capacity() * sizeof(Node); }

private:
    struct Node { std::uint32_t key, first, sibling, value; unsigned char offset, length; };

    std::uint32_t build(std::uint32_t start, std::uint32_t end, std::size_t offset) {
        const auto common = std::mismatch(keys_.at(start).begin() + offset, keys_.at(start).end(), keys_.at(end - 1).begin() + offset);
        const auto boundary = static_cast<std::size_t>(common.first - keys_.at(start).begin());
        const auto node = static_cast<std::uint32_t>(nodes_.size());
        nodes_.push_back({start, absent, absent, end - start == 1 ? start : absent,
                          static_cast<unsigned char>(offset), static_cast<unsigned char>(boundary - offset)});
        if (end - start == 1) return node;
        auto position = start;
        while (position < end) {
            auto next = position + 1;
            while (next < end && keys_.at(next)[boundary] == keys_.at(position)[boundary]) ++next;
            const auto child = build(position, next, boundary);
            nodes_[child].sibling = nodes_[node].first;
            nodes_[node].first = child;
            position = next;
        }
        return node;
    }

    const Keys& keys_;
    std::vector<Node> nodes_;
};

template<class Index>
void benchmark(const char* label, const Keys& keys, const std::vector<unsigned>& queries) {
    const auto started = Clock::now();
    const Index index(keys);
    const auto initialized = Clock::now();
    std::uint64_t checksum = 0;
    for (const auto query : queries) checksum += index.find(keys.at(query));
    const auto finished = Clock::now();
    std::uint64_t expected = 0;
    for (const auto query : queries) expected += query;
    if (checksum != expected || index.find("term9999999") != absent) std::exit(1);
    const auto microseconds = std::chrono::duration<double, std::micro>(finished - initialized).count();
    const auto initialization = std::chrono::duration<double, std::milli>(initialized - started).count();
    std::cout << label << ',' << keys.bytes() << ',' << index.bytes() << ',' << initialization << ',' << microseconds / queries.size() << '\n';
}

}

int main() {
    const Keys keys(100000);
    std::mt19937 random(4321);
    std::uniform_int_distribution<unsigned> choose(0, keys.size() - 1);
    std::vector<unsigned> queries(250000);
    std::generate(queries.begin(), queries.end(), [&] { return choose(random); });
    std::cout << "layout,key_bytes,index_bytes,build_ms,lookup_us\n";
    benchmark<Sorted>("sorted", keys, queries);
    benchmark<Hash>("hash", keys, queries);
    benchmark<Trie>("trie", keys, queries);
    benchmark<Radix>("radix", keys, queries);
}

// Aggregate the anonymous stream without writing watches, product keys or times.
#include <algorithm>
#include <array>
#include <bitset>
#include <cstdint>
#include <iostream>
#include <numeric>
#include <stdexcept>
#include <vector>

namespace {
constexpr int width = 100;
constexpr int day = 86400;
using Bits = std::bitset<width>;
using Count = int64_t;
enum Metric {
    ticks, watches, items, batches, groups, groupRows, heads, indexRows,
    cold, refreshed, unrelated, sent, wanted, checks, gone, peak,
    items10, watches10, items100, watches100, items256, watches256,
    deltaCold, deltaPages, deltaRows, deltaWanted,
    sizeOfRow
};
using Row = std::array<Count, sizeOfRow>;
struct Watch {
    int product, owner, start, end, entry, shortEnd, longEnd;
};
struct Event {
    int product, owner, delta;
};
struct Cache {
    Bits active, dirty;
    bool loaded = false;
};
void require(bool ok) {
    if (!ok) throw std::runtime_error("invalid fleet timeline");
}
int tick(int second) { return (second + 299) / 300; }
bool outside(int second) { return second < 24 * day || second >= 54 * day; }

// Stable permutation for synthetic page assignment. No seller sort order assumed.
uint64_t order(uint64_t i) {
    i += 0x9e3779b97f4a7c15ULL;
    i = (i ^ (i >> 30)) * 0xbf58476d1ce4e5b9ULL;
    i = (i ^ (i >> 27)) * 0x94d049bb133111ebULL;
    return i ^ (i >> 31);
}
struct Catalog {
    int products, pages;
    std::vector<std::vector<int>> changes, changedItems;
    std::vector<std::vector<Bits>> revised;
    int widthOf(int page) const { return std::min(width, products - page * width); }

    Catalog(int n, int limit, const std::vector<std::pair<int, int>>& revisions,
            std::vector<Watch>& subscriptions)
        : products(n), pages((n + width - 1) / width), changes(limit), changedItems(limit),
          revised(limit, std::vector<Bits>(pages)) {
        std::vector<int> items(n), slots(n);
        std::iota(items.begin(), items.end(), 0);
        std::sort(items.begin(), items.end(), [](int a, int b) {
            return order(a) < order(b);
        });
        for (int i = 0; i < n; ++i) slots[items[i]] = i;
        for (auto& w : subscriptions) w.product = slots[w.product];
        for (auto [item, second] : revisions) {
            int t = tick(second), pos = slots[item], page = pos / width;
            if (t == limit) continue;
            changedItems[t].push_back(pos);
            auto& mask = revised[t][page];
            if (mask.none()) changes[t].push_back(page);
            mask.set(pos % width);
        }
    }
};

// Collect exact occupancy on each tick from interval endpoints. Delta updates
// avoid enumerating every watch on every tick. Dirty masks include inactive items.
void replay(const Catalog& catalog, const std::vector<Watch>& subscriptions,
            int duration, int owners) {
    const int limit = static_cast<int>(catalog.changes.size());
    std::vector<std::vector<Event>> updates(limit + 1);
    for (auto& w : subscriptions) {
        int a = tick(w.start), b = tick(w.end);
        if (duration && w.entry >= 0) {
            int due = tick(w.entry), stop = duration == 1 ? w.shortEnd : w.longEnd;
            if (due * 300 < stop) {
                require(a <= due && due < b);
                b = due + 1;
            }
        }
        if (a == b) continue;
        updates[a].push_back({w.product, w.owner % owners, 1});
        updates[b].push_back({w.product, w.owner % owners, -1});
    }
    Row current{}, sums[2]{};
    std::vector<int> occupancy(catalog.products * owners), required(owners);
    std::vector<Cache> caches(catalog.pages * owners);
    std::vector<int> candidates, lastActive(owners, -2);
    for (int t = 0; t < limit; ++t) {
        candidates.clear();
        for (auto [product, owner, delta] : updates[t]) {
            int page = product / width, index = page * owners + owner;
            auto& cache = caches[index];
            int& n = occupancy[product * owners + owner];
            int before = n;
            n += delta;
            require(n >= 0);
            current[watches] += delta;
            for (auto [threshold, at] :
                 {std::pair{10, items10}, {100, items100}, {256, items256}}) {
                current[at] += (n >= threshold) - (before >= threshold);
                current[at+1] += (n >= threshold ? n : 0) -
                                 (before >= threshold ? before : 0);
            }
            if (n && before) continue;
            int& count = required[owner];
            current[items] += delta;
            bool active = cache.active.any();
            cache.active.set(product % width, n != 0);
            if (active != cache.active.any()) {
                current[groups] += delta;
                current[groupRows] += delta * catalog.widthOf(page);
                if (n) candidates.push_back(index);
            }
            count += delta;
            require(count >= 0);
        }
        current[ticks] = 1;
        current[batches] = current[heads] = 0;
        for (int k = deltaCold; k <= deltaWanted; ++k) current[k] = 0;
        const auto& updatesNow = catalog.changedItems[t];
        for (int owner = 0; owner < owners; ++owner) {
            int n = required[owner];
            if (!n) continue;
            current[batches] += (n + width - 1) / width;
            ++current[heads];
            if (lastActive[owner] != t - 1) {
                ++current[deltaCold];
                current[deltaPages] += catalog.pages;
                current[deltaRows] += catalog.products;
                current[deltaWanted] += n;
            } else {
                current[deltaPages] += std::max(1, (int(updatesNow.size()) + width - 1) / width);
                current[deltaRows] += updatesNow.size();
                for (int product : updatesNow)
                    current[deltaWanted] += occupancy[product * owners + owner] > 0;
            }
            lastActive[owner] = t;
        }
        current[indexRows] = current[heads] * catalog.pages;
        for (int page : catalog.changes[t]) {
            for (int i = page * owners; i < (page + 1) * owners; ++i) {
                auto& cache = caches[i];
                cache.dirty |= catalog.revised[t][page];
                if (cache.active.any()) candidates.push_back(i);
            }
        }
        for (int k = cold; k <= gone; ++k) current[k] = 0;
        for (int index : candidates) {
            auto& cache = caches[index];
            if (!cache.active.any() || (cache.loaded && cache.dirty.none())) continue;
            int page = index / owners;
            if (cache.loaded) {
                ++current[refreshed];
                current[unrelated] += (cache.dirty & cache.active).none();
            } else {
                ++current[cold];
                cache.loaded = true;
            }
            current[sent] += catalog.widthOf(page);
            current[wanted] += cache.active.count();
            if (t + 1 < limit) {
                ++current[checks];
                current[gone] += catalog.revised[t+1][page].any();
            }
            cache.dirty.reset();
        }
        for (int j = 0; j <= int(outside(t*300)); ++j) {
            for (int k = 0; k < sizeOfRow; ++k) sums[j][k] += current[k];
            sums[j][peak] = std::max(sums[j][peak], current[watches]);
        }
    }
    for (int j = 0; j < 2; ++j) {
        std::cout << "R " << duration << " " << owners << " " << j;
        for (auto count : sums[j]) std::cout << " " << count;
        std::cout << "\n";
    }
}
}  // namespace

int main(int argc, char** argv) {
    require(argc == 2);
    int limit = std::stoi(argv[1]);
    require(limit > 0 && limit <= 41760);
    std::ios::sync_with_stdio(false);
    std::cin.tie(nullptr);
    std::vector<Watch> subscriptions;
    std::vector<std::pair<int, int>> revisions;
    char type;
    int products = 0;
    Count opportunity[2]{}, shortHit[2][4]{}, longHit[2][4]{};
    constexpr int delays[] = {0,1,3,6};
    while (std::cin >> type) {
        int item;
        require(bool(std::cin >> item) && item >= 0 && item < 54000);
        products = std::max(item + 1, products);
        if (type == 'P') {
            int second;
            require(bool(std::cin >> second) && second >= 0 && second < limit * 300);
            revisions.emplace_back(item, second);
        } else {
            Watch w{};
            w.product = item;
            require(type == 'R' && bool(std::cin >> w.owner >> w.start >> w.end
                                         >> w.entry >> w.shortEnd >> w.longEnd));
            require(0 <= w.owner && w.owner < 100 && 0 <= w.start &&
                    w.start < w.end && w.end <= limit * 300);
            if (w.entry != -1) {
                require(w.start <= w.entry && w.entry < w.shortEnd &&
                        w.shortEnd <= w.longEnd && w.longEnd <= w.end);
                for (int j = 0; j <= int(outside(w.entry)); ++j) {
                    ++opportunity[j];
                    for (int k = 0; k < 4; ++k) {
                        int due = (tick(w.entry) + delays[k]) * 300;
                        shortHit[j][k] += due < w.shortEnd;
                        longHit[j][k] += due < w.longEnd;
                    }
                }
            } else {
                require(w.shortEnd == -1 && w.longEnd == -1);
            }
            subscriptions.push_back(w);
        }
    }
    require(std::cin.eof() && products && !subscriptions.empty());
    Catalog catalog(products, limit, revisions, subscriptions);
    Count newVersions = 0;
    for (int t = 1; t < limit; ++t) newVersions += catalog.changes[t].size();
    std::cout << "C " << products << " " << catalog.pages << " "
              << subscriptions.size() << " " << revisions.size()
              << " " << newVersions << "\n";
    std::cout << "D " << catalog.changedItems[0].size();
    for (int depth : {1,2,4,8}) {
        Count total = 0, peak = 0;
        for (int t = 1; t < limit; ++t) {
            total += catalog.changedItems[t].size();
            if (t > depth) total -= catalog.changedItems[t-depth].size();
            peak = std::max(peak, total);
        }
        std::cout << " " << peak;
    }
    std::cout << "\n";
    for (int j = 0; j < 2; ++j) {
        std::cout << "H " << j << " " << opportunity[j];
        for (int k = 0; k < 4; ++k)
            std::cout << " " << shortHit[j][k] << " " << longHit[j][k];
        std::cout << "\n";
    }
    replay(catalog, subscriptions, 0, 1);
    for (int duration : {1, 2})
        for (int owners : {1, 10, 100})
            replay(catalog, subscriptions, duration, owners);
}

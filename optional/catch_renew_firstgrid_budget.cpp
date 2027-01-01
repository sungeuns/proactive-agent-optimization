// Local, finite event replay. Each cap is applied at each check, never in arrears.
// The stock and final quote must still be confirmed by an actual consumer.
#include <algorithm>
#include <array>
#include <cstdint>
#include <deque>
#include <fstream>
#include <iostream>
#include <map>
#include <set>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>
#include <ext/pb_ds/assoc_container.hpp>
#include <ext/pb_ds/tree_policy.hpp>

namespace {
using namespace __gnu_pbds;
using Keys = tree<int, null_type, std::less<int>, rb_tree_tag,
                  tree_order_statistics_node_update>;
using Total = std::int64_t;
constexpr int STEP = 300, PART = 64;
constexpr std::array<int, 9> CAPS{1, 2, 3, 4, 8, 16, 32, 64, 100};
constexpr std::array<int, 4> SPLITS{1, 64, 1024, 8192};

void require(bool ok) {
    if (!ok) throw std::runtime_error("invalid budget replay");
}

struct Window {
    int tick, early, late;
    bool november;
};

struct Event {
    int tick, id;
    char kind;
    Window w;
};

struct Data {
    int ticks;
    std::vector<int> shard{0};
    std::vector<Event> items;
    std::vector<int> changes, issued, allChanges, allIssued;
    int eligible = 0;
    void read(const char* path) {
        int count;
        require(bool(std::cin >> count) && count > 0);
        for (int i = 0, slot; i < count; ++i) {
            require(bool(std::cin >> slot) && 0 <= slot && slot < SPLITS.back());
            shard.push_back(slot);
        }
        std::ifstream f(path);
        require(bool(f));
        int t, id, x, y, prev = -1;
        char k;
        std::vector<int> price(count + 1);
        issued.assign(ticks, 0);
        allIssued.assign(ticks, 0);
        while (f >> t >> k >> id >> x >> y) {
            require(t >= 0 && prev <= t && id > 0 && id <= count && t <= ticks * STEP);
            prev = t;
            int tick = (t + STEP - 1) / STEP;
            if (k == 'W') ++eligible;
            if (tick >= ticks) continue;
            if (k == 'P' || k == 'D') {
                if (k == 'D' || (price[id] > 0 && x > price[id])) {
                    changes.push_back(id);
                    ++issued[tick];
                }
                if (k == 'P') {
                    price[id] = x;
                    allChanges.push_back(id);
                    ++allIssued[tick];
                }
            } else {
                require(k == '+' || k == '-' || k == 'W');
                if (k == 'W') require(0 < x && x <= y && t + y <= ticks * STEP);
                // The first scored date is 2019-10-08 UTC.
                items.push_back({tick, id, k,
                                 {tick, t + x, t + y, 24 * 86400 <= t && t < 54 * 86400}});
            }
        }
        require(f.eof());
        for (int i = 1; i < ticks; ++i) {
            issued[i] += issued[i - 1];
            allIssued[i] += allIssued[i - 1];
        }
    }
};

struct Score {
    Total calls = 0, heads = 0, files = 0, prices = 0, high = 0;
    Total firstS = 0, firstL = 0, shortHit = 0, longHit = 0;
    Total outsideS = 0, outsideL = 0, clippedS = 0, clippedL = 0;
    Total fallback = 0, unread = 0;

    void serve(const Window& w, int tick, bool front = true) {
        require(w.tick <= tick);
        bool s = tick * STEP < w.early, l = tick * STEP < w.late;
        firstS += s && w.tick == tick;
        firstL += l && w.tick == tick;
        shortHit += s;
        longHit += l;
        outsideS += s && !w.november;
        outsideL += l && !w.november;
        clippedS += s && front;
        clippedL += l && front;
    }

    void print(int split, std::string name, int cap) const {
        require(high <= cap && calls == heads + files + prices);
        std::cout << "S " << split << ' ' << name << ' ' << cap << ' ' << calls << ' '
                  << heads << ' ' << files << ' ' << prices << ' ' << high << ' '
                  << firstS << ' ' << firstL << ' ' << shortHit << ' ' << longHit << ' '
                  << outsideS << ' ' << outsideL << ' ' << clippedS << ' ' << clippedL
                  << ' ' << fallback << ' ' << unread << '\n';
    }
};

// Rank/select avoids materializing billions of unchanged page visits.
// A page can contain several watched products and one product several watches.
struct Query {
    int cap, pack, last = -1;
    Score* score;
    struct Marker { Window w; bool front; };
    std::map<int, std::vector<Marker>> pending;

    Query(int limit, int per, Score& out) : cap(limit), pack(per), score(&out) {}

    void run(const Keys& pages, int tick, int duration) {
        int n = int(pages.size());
        if (!n || !duration) return;
        require(duration > 0);
        int start = int(pages.order_of_key(last + 1)) % n;
        int take = std::min(n, cap * pack), calls = (take + pack - 1) / pack;
        score->calls += Total(duration) * calls;
        score->prices += Total(duration) * calls;
        score->high = std::max(score->high, Total(calls));
        Total work = Total(take) * duration;
        int end = int((start + work - 1) % n);
        // Visit all keys iff the circular interval spans at least n elements.
        int old = last;
        last = *pages.find_by_order(end);
        if (pending.empty()) return;
        auto handle = [&](auto it, auto stop) {
            while (it != stop) {
                auto here = it++;
                if (pages.find(here->first) != pages.end()) {
                    int rank = int(pages.order_of_key(here->first));
                    int offset = (rank + n - start) % n;
                    require(offset < work);
                    for (const auto& p : here->second) {
                        score->serve(p.w, tick + offset / take, p.front);
                    }
                } else {
                    // The product left the watchlist before this interval.
                    for (const auto& p : here->second) require(p.w.late <= tick * STEP);
                }
                pending.erase(here);
            }
        };
        if (work >= n) {
            handle(pending.begin(), pending.end());
        } else if (last > old) {
            handle(pending.upper_bound(old), pending.upper_bound(last));
        } else {
            handle(pending.upper_bound(old), pending.end());
            handle(pending.begin(), pending.upper_bound(last));
        }
    }
};

struct Histogram {
    std::map<int, Total> freq;
    int peak = 0;
    Total active = 0, occupied = 0;
    void add(int n, int duration) {
        if (!duration) return;
        freq[n] += duration;
        peak = std::max(n, peak);
        active += Total(n) * duration;
        if (n) occupied += duration;
    }
    int quantile(int q) const {
        Total seen = 0;
        for (auto [n, d] : freq) {
            if (n && (seen += d) * 100 >= occupied * q) return n;
        }
        return 0;
    }
    void print(int split) const {
        std::cout << "H " << split << ' ' << active << ' ' << occupied << ' '
                  << peak << ' ' << quantile(10) << ' ' << quantile(50) << ' '
                  << quantile(95) << '\n';
    }
};

using Scores = std::array<Score, CAPS.size()>;

void round_robin(const std::vector<std::vector<Event>>& clients, int ticks,
                 int width, bool shuffled, int count) {
    int split = int(clients.size());
    Histogram dist;
    Scores ordinary, batch;
    std::vector<int> members((std::max(65536, count) + width - 1) / width);
    for (const auto& stream : clients) {
        if (stream.empty()) continue;
        Keys pages;
        std::vector<Query> queries;
        for (size_t i = 0; i < CAPS.size(); ++i) {
            queries.emplace_back(CAPS[i], 1, ordinary[i]);
            if (width == 1) queries.emplace_back(CAPS[i], 100, batch[i]);
        }
        int now = 0;
        auto advance = [&](int until) {
            if (now == until) return;
            if (width == 1) dist.add(int(pages.size()), until - now);
            for (auto& q : queries) q.run(pages, now, until - now);
            now = until;
        };
        for (const auto& event : stream) {
            advance(event.tick);
            int index = event.id - 1;
            // An odd multiplier gives a fixed, invertible order on 16-bit slots.
            if (shuffled) index = (40503u * unsigned(index) + 2777u) & 65535u;
            int page = index / width;
            if (event.kind == '+') {
                if (++members.at(page) == 1) pages.insert(page);
            } else if (event.kind == '-') {
                require(members.at(page) > 0);
                if (--members[page] == 0) pages.erase(page);
            } else {
                for (auto& q : queries) {
                    q.pending[page].push_back({event.w, width != 24 || index % width < 6});
                }
            }
        }
        advance(ticks);
        for (int page : pages) members[page] = 0;
    }
    if (width == 1) dist.print(split);
    std::string name = width == 1 ? "single" : (shuffled ? "spread" : "page") +
                                                    std::to_string(width);
    for (size_t i = 0; i < CAPS.size(); ++i) {
        ordinary[i].print(split, name, CAPS[i]);
        if (width == 1) batch[i].print(split, "include100", CAPS[i]);
    }
}

// A marker high water is not committed until the batch of price reads completes.
// The simulation only exposes IDs after all necessary files have been charged.
struct Reader {
    int cursor = 0, goal = 0, next = 0, stop = 0;
    bool loading = false, force = false;
    std::deque<int> queue;

    void poll(const Data& data, int tick, int cap, bool recent, Score& out,
              const std::set<int>& active, std::vector<std::vector<Window>>& waiting) {
        int left = cap;
        bool polled = false;
        int end = data.issued[tick];
        while (left > 0) {
            if (!loading && queue.empty()) {
                cursor = goal;
                if (polled) break;
                polled = true;
                --left;
                ++out.heads;
                goal = end;
                if (goal == cursor) break;
                loading = true;
                force = false;
                next = cursor / PART;
                int incomplete = goal - (recent ? PART : 0);
                stop = incomplete > cursor ? (incomplete + PART - 1) / PART : next;
            }
            if (loading) {
                if (next < stop && (end - 1) / PART - next >= PART) {
                    force = true;
                    ++out.fallback;
                    next = stop;
                }
                int read = std::min(left, stop - next);
                out.files += read;
                left -= read;
                next += read;
                if (next < stop) break;
                if (force) {
                    queue.assign(active.begin(), active.end());
                } else {
                    std::set<int> want;
                    for (int i = cursor; i < goal; ++i) {
                        int id = data.changes.at(i);
                        if (active.count(id)) want.insert(id);
                    }
                    queue.assign(want.begin(), want.end());
                }
                loading = false;
                if (queue.empty()) cursor = goal;
            }
            int checked = 0;
            while (!queue.empty() && checked < 100 && left > 0) {
                int id = queue.front();
                queue.pop_front();
                if (!active.count(id)) continue;
                ++checked;
                for (const auto& w : waiting[id]) out.serve(w, tick);
                waiting[id].clear();
            }
            if (checked) {
                ++out.prices;
                --left;
            }
            if (queue.empty()) cursor = goal;
        }
        int spent = cap - left;
        out.high = std::max(out.high, Total(spent));
        out.calls += spent;
    }
};

void signals(const Data& data, int split, int cap, bool recent) {
    std::vector<Reader> readers(split);
    std::vector<std::set<int>> active(split);
    std::vector<std::vector<Window>> waiting(data.shard.size());
    Score result;
    size_t pos = 0;
    for (int tick = 0; tick < data.ticks; ++tick) {
        while (pos < data.items.size() && data.items[pos].tick == tick) {
            const auto& evt = data.items[pos++];
            auto& client = active[data.shard[evt.id] % split];
            if (evt.kind == '+') require(client.insert(evt.id).second);
            else if (evt.kind == '-') require(client.erase(evt.id) == 1);
            else waiting[evt.id].push_back(evt.w);
        }
        for (int slot = 0; slot < split; ++slot) {
            readers[slot].poll(data, tick, cap, recent, result, active[slot], waiting);
        }
    }
    for (const auto& r : readers) result.unread += data.issued.back() - r.cursor;
    result.print(split, recent ? "tailParts" : "headParts", cap);
}

// Post-plan extension. A merchant can put current offers directly on change pages.
// Serve the old row with the CURRENT value, never with the historical quote.
void current(const Data& data, bool all, int width, int cap, const std::string& rule) {
    const auto& changes = all ? data.allChanges : data.changes;
    const auto& issued = all ? data.allIssued : data.issued;
    std::vector<std::vector<Window>> pending(data.shard.size());
    Score score;
    size_t offset = 0;
    int cursor = 0, end = 0, older = 0, abandoned = 0, peak = 0, rows = 0;
    for (int tick = 0; tick < data.ticks; ++tick) {
        while (offset < data.items.size() && data.items[offset].tick == tick) {
            const auto& e = data.items[offset++];
            if (e.kind == 'W') pending[e.id].push_back(e.w);
        }
        int top = issued[tick], used = 0;
        peak = std::max(peak, top - cursor);
        while (used < cap) {
            int lo, hi;
            ++used;
            if (rule == "fifo") {
                lo = cursor;
                hi = std::min(top, cursor + width);
                cursor = hi;
            } else {
                if (older == cursor) older = end = top;
                hi = older;
                lo = std::max(cursor, older - width);
                older = lo;
                if (older == cursor) older = cursor = end;
            }
            for (int i = lo; i < hi; ++i) {
                int id = changes[i];
                for (const auto& w : pending[id]) score.serve(w, tick);
                pending[id].clear();
            }
            rows += hi - lo;
            if (cursor == top) break;
        }
        if (rule == "discard") {
            abandoned += older - cursor;
            older = cursor = end;
        }
        score.calls += used;
        score.high = std::max(score.high, Total(used));
    }
    int waiting = rule == "fifo" ? issued.back() - cursor : issued.back() - end + older - cursor;
    require(rows + waiting + abandoned == issued.back() && score.high <= cap);
    std::cout << "F " << (all ? "state" : "price") << ' ' << rule << width << ' '
              << cap << ' ' << score.calls << ' ' << score.high << ' ' << rows << ' '
              << peak << ' ' << abandoned << ' ' << waiting << ' '
              << score.firstS << ' ' << score.firstL << ' ' << score.shortHit << ' '
              << score.longHit << ' ' << score.outsideS << ' ' << score.outsideL << '\n';
}
} // namespace

int main(int argc, char** argv) {
    require(argc == 3);
    Data data;
    data.ticks = std::stoi(argv[2]);
    require(data.ticks > 0 && data.ticks <= 41760);
    data.read(argv[1]);
    int count = int(data.shard.size()) - 1;
    require(count <= 65536);
    std::cout << "A " << data.ticks << ' ' << count << ' ' << data.changes.size()
              << ' ' << data.eligible << ' ' << data.allChanges.size() << '\n';
    for (int split : SPLITS) {
        std::vector<std::vector<Event>> clients(split);
        for (const auto& event : data.items) {
            clients[data.shard[event.id] % split].push_back(event);
        }
        round_robin(clients, data.ticks, 1, false, count);
        for (int width : {24, 100}) {
            for (bool shuffled : {false, true}) {
                round_robin(clients, data.ticks, width, shuffled, count);
            }
        }
        if (split <= 64) {
            for (int cap : CAPS) {
                signals(data, split, cap, false);
                signals(data, split, cap, true);
            }
        }
        std::cout.flush();
    }
    for (bool all : {false, true}) {
        for (int width : {24, 100}) {
            for (int cap : CAPS) {
                for (const std::string rule : {"fifo", "repair", "discard"})
                    current(data, all, width, cap, rule);
            }
        }
    }
    return 0;
}

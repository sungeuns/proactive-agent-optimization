// Anonymous reconnect reducer. The Python runner supplies the unchanged
// Patrol TSV parser, first sample of each hour and panel time boundaries.
#include <tuple>

using Header = array<int, 9>;
using Histogram = map<Header, I>;
using Counts = array<I, 7>;

struct Panel {
    map<int, Counts> sizes;
    map<pair<int, int>, Histogram> records;

    void reconnect(const Day& d, int end, int start, int offset, I limit) {
        auto& cells = records[{end, offset}];
        const bool inside = d[end].total() <= limit;
        // Treat the exact amount originally notified as a known checkpoint.
        ensure(start >= 0 && start <= end / 2 && d[start].total() <= limit);
        int high = -1;
        bool dipped = false;
        I price = 0, fee = 0;
        for (int j = start; j < end; ++j) {
            if (d[j].total() > limit) high = j;
            else if (high >= 0) dipped = true;
            price = max(price, d[j].price);
            fee = max(fee, d[j].fee);
        }
        // 0 stayed low, 1 live return, 2 closed with no return, 3 closed after return.
        const int state = inside ? int(high >= 0) : 2 + int(dipped);
        if (!inside) {
            ++cells[{end-start, state, 0,0,0,0,0,0,0}];
            return;
        }
        int revisions = 1, peaks = 1;
        I maximum = d[end].total();
        int age = 0, rev = 0, peak = 0, only_fee = 0;
        // Use only rows after the original notification. A single live quote is
        // always present, even if all observed amounts in the window are equal.
        for (int j = end - 1; j > start; --j) {
            revisions += !(d[j] == d[j+1]);
            if (d[j].total() > maximum) {
                maximum = d[j].total();
                ++peaks;
            }
            if (j == high) {
                age = end - j + 1;
                rev = revisions;
                peak = peaks;
                only_fee = d[j].price == d[j+1].price;
            }
        }
        const int guesses = int(price + d[end].fee > limit) + 2*int(price + fee > limit);
        ++cells[{end-start,state,age,rev,peak,revisions,peaks,guesses,only_fee}];
    }

    void window(const Day& d, int present, int end) {
        auto& v = sizes[end];
        ++v[0];
        if (present <= end) { ++v[1]; return; }
        for (int j = 0; j <= end; ++j)
            if (!d[j].usable()) { ++v[2]; return; }
        for (int j = 1; j <= end; ++j)
            if (d[j].flags != d[0].flags) { ++v[3]; return; }
        ++v[4];
        const I origin = d[0].total();
        v[5] += d[end].total() <= origin * 95 / 100;
        v[6] += d[end].total() <= origin * 99 / 100;
        for (int pct: {-5,-1,0,1,5}) {
            I limit = origin * (100 + pct) / 100;
            int start = 0;
            while (start <= end / 2 && d[start].total() > limit) ++start;
            if (start <= end / 2) reconnect(d,end,start,pct,limit);
        }
    }

    // The original TSV sampler calls score() for complete and incomplete windows.
    void score(const Day& d, const string&, int present) { window(d,present,24); }
    void finishItem() {}

    void daily(const map<int,Hour>& hours, int first, int last) {
        // The earliest observation in the earliest hour is the first daily value.
        for (int day = first; day + 14 <= last; day += 14) {
            array<const Hour*,15> at{};
            for (int j = 0; j <= 14; ++j) {
                auto it = hours.lower_bound((j+day)*24);
                if (it != hours.end() && it->first / 24 == j+day)
                    at[j] = &it->second;
            }
            if (!at[0]) continue;
            for (const auto& [seller, value]: at[0]->sellers) {
                Day d{};
                d[0] = value;
                int present = 1;
                for (int j = 1; j <= 14; ++j) {
                    if (!at[j]) continue;
                    auto it = at[j]->sellers.find(seller);
                    if (it != at[j]->sellers.end()) {
                        d[j] = it->second;
                        ++present;
                    }
                }
                window(d,present,14);
            }
        }
    }

    void write() const {
        for (const auto& [end,v]: sizes) {
            cout<<"size "<<end;
            for (auto x:v) cout<<' '<<x;
            cout<<'\n';
        }
        for (const auto& [panel,cells]: records)
            for (const auto& [row,count]: cells) {
                cout<<"cell "<<panel.first<<' '<<panel.second;
                for (auto x:row) cout<<' '<<x;
                cout<<' '<<count<<'\n';
            }
    }
};

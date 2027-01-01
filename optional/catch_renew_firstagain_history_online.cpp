// Alternative retention. Positions are relative to the start of the panel, never a user.
struct Online {
    using State = vector<int>;
    struct Log {
        array<State,3> kept;
        array<bool,3> evicted{};
        void publish(const Day& d, int at) {
            for (int method=0; method<3; ++method) {
                auto& v = kept[method];
                while (!v.empty() && d[v.back()].total() <= d[at].total()) v.pop_back();
                v.push_back(at);
                if (v.size() <= 8) continue;
                evicted[method]=true;
                int discard=method;
                if (method==2) {
                    auto area=[&](int i) {
                        return (v[i]-(i>0 ? v[i-1] : -1)) * (d[v[i]].total()-d[v[i+1]].total());
                    };
                    discard=0;
                    for (int i=1; i<8; ++i)
                        if (area(i)<area(discard)) discard=i;
                }
                v.erase(v.begin()+discard);
            }
        }
    };
    Log log;
    using Totals = array<I,8>;
    map<array<int,3>, Totals> counts;
    void reset(const Day& d,int end) {
        log = Log{};
        for (int i=0;i<=end;++i) log.publish(d,i);
    }
    void result(const Day& d, int end, int start, int offset, I limit, bool live) {
        if (d[end].total()>limit) return;
        for(int m=0;m<3;++m) {
            const auto& v=log.kept[m];
            bool found=false, stale=false;
            for (int t:v) {
                if(d[t].total()>limit) {
                    stale=true;
                    if (t>start) found=true;
                }
            }
            ensure(!found || live);
            auto& c=counts[{end,offset,m}];
            ++c[0];
            c[1]+=live;
            c[2]+=found;
            c[3]+=stale && !live;
            c[4]+=v.size();
            c[5]+=log.evicted[m];
            c[6]+=live && log.evicted[m];
            c[7]+=found && log.evicted[m];
        }
    }
    void emit() const {
        for(const auto& [key,c]:counts) {
            cout<<"online";
            for(auto k:key) cout<<' '<<k;
            for(auto x:c) cout<<' '<<x;
            cout<<'\n';
        }
    }
};

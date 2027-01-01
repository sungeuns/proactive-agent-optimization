// Compiled after the pinned patrol_hour.cpp declarations. Use the exact same
// Source::read first product-hour and conflict rules, then process one product
// at a time. No identifiers or quotes in the aggregate result.
constexpr int TRAIN = 28*24, TEST = 7*24, STOP = TRAIN+TEST;
constexpr int FIRST = 16377*24-1; // 2014-11-02 23 UTC
constexpr int MONDAY = (FIRST+TRAIN+1)*3600;

struct Retail : Source {
    Retail():Source(0,0){}
    unordered_map<string,int> shops;
    array<array<I,48>,3> clock{};
    I anchors=0, valid=0, eligible=0, missing=0, adjacent=0, testPairs=0;

    void finish() {
        if(product.empty()) return;
        ensure(finished.insert(product).second);
        array<const Hour*,STOP+1> slots{};
        for(const auto& [h,slot]:data) {
            if(h>=FIRST && h<=FIRST+STOP) slots[h-FIRST]=&slot;
        }
        if(slots[0]) for(const auto& [seller,r]:slots[0]->sellers) {
            ++anchors;
            if(!r.usable()) continue;
            ++valid;
            array<I,STOP+1> p{};
            for(int t=0;t<=STOP;++t) if(slots[t]) {
                const auto& rows=slots[t]->sellers;
                auto v=rows.find(seller);
                if(v!=rows.end() && v->second.usable() && v->second.flags==r.flags)
                    p[t]=v->second.total();
            }
            int count=0;
            for(int t=1;t<=TRAIN;++t) count+=(p[t-1] && p[t]);
            if(!p[TRAIN] || count<TRAIN*3/4) continue;
            ++eligible;
            adjacent+=count;
            const I cap=r.total()*95/100;
            int gaps=0;
            for(int t=TRAIN+1;t<=STOP;++t) {
                gaps+=!p[t];
                testPairs+=(p[t-1] && p[t]);
            }
            missing+=gaps;
            // Temporary anonymous ordinal solely for batching by merchant.
            int shop=shops.emplace(seller,int(shops.size())).first->second;
            cout<<"w "<<shop<<' '<<gaps;
            for(int t=1;t<=TRAIN;++t) if(p[t-1] && p[t]) {
                int s=slots[t]->timestamp%86400;
                ++clock[0][s/1800];
                if(p[t]<p[t-1]) {
                    ++clock[1][s/1800];
                    cout<<' '<<s+((p[t]<=cap && p[t-1]>cap)?86400:0);
                }
            }
            cout<<" |";
            for(int t=TRAIN+1;t<=STOP;++t) {
                if(!p[t] || p[t]>cap || p[t-1]<=cap) continue;
                int start=slots[t]->timestamp-MONDAY;
                ++clock[2][start%86400/1800];
                int u=t;
                while(u<STOP && p[u+1] && p[u+1]<=cap) ++u;
                int end=(u==STOP)?TEST*3600+1:
                    (p[u+1]?slots[u+1]->timestamp-MONDAY:(u-TRAIN)*3600);
                cout<<' '<<slots[t-1]->timestamp-MONDAY<<' '<<start<<' '
                    <<slots[u]->timestamp-MONDAY<<' '<<end;
            }
            cout<<'\n';
        }
        data.clear();
        product.clear();
    }
    void report() const {
        cout<<"n "<<raw<<' '<<finished.size()<<' '<<anchors<<' '<<valid<<' '
            <<eligible<<' '<<shops.size()<<' '<<adjacent<<' '<<missing<<' '<<testPairs<<'\n';
        for(const auto& bins:clock) {
            cout<<"c";
            for(I n:bins) cout<<' '<<n;
            cout<<'\n';
        }
    }
};

int main() {
    ios::sync_with_stdio(false);
    cin.tie(nullptr);
    Retail panel;
    string line;
    Fields fields{};
    while(getline(cin,line)) {
        if(!line.empty() && line.back()=='\r') line.pop_back();
        string_view rest(line);
        for(int i=0;i<14;++i) {
            auto pos=rest.find('\t');
            ensure((pos==string_view::npos)==(i==13));
            fields[i]=rest.substr(0,pos);
            if(i<13) rest.remove_prefix(pos+1);
        }
        if(fields[0]!=panel.product) panel.finish();
        panel.read(fields);
    }
    ensure(cin.eof());
    panel.finish();
    panel.report();
}

// Compiled after patrol_hour.cpp declarations. Keep the gap_retail eligibility
// and denominator intact. Only the returned test observations mask fee changes.
constexpr int TRAIN = 28*24, TEST = 7*24, STOP = TRAIN+TEST;
constexpr int FIRST = 16377*24-1; // 2014-11-02 23 UTC

struct Retail : Source {
    Retail():Source(0,0){}
    unordered_map<string,size_t> shops;
    vector<vector<string>> groups;
    I anchors=0, valid=0, eligible=0, adjacent=0;
    I missing=0, pairs=0, episodes=0, changedFee=0;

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
            array<bool,STOP+1> sameFee{};
            for(int t=0;t<=STOP;++t) if(slots[t]) {
                const auto& rows=slots[t]->sellers;
                auto v=rows.find(seller);
                if(v!=rows.end() && v->second.usable() && v->second.flags==r.flags) {
                    p[t]=v->second.total();
                    sameFee[t]=(v->second.fee==r.fee);
                }
            }
            int count=0;
            for(int t=1;t<=TRAIN;++t) count+=(p[t-1] && p[t]);
            if(!p[TRAIN] || count<TRAIN*3/4) continue;
            ++eligible;
            adjacent+=count;
            const I cap=r.total()*95/100;
            string week(TEST,'-');
            for(int t=TRAIN+1;t<=STOP;++t) {
                // Prior study included the transition from Sunday 23 UTC.
                missing+=!p[t];
                pairs+=(p[t-1] && p[t]);
                episodes+=(p[t] && p[t]<=cap && p[t-1]>cap);
                if(!p[t]) continue;
                if(!sameFee[t]) { ++changedFee; continue; }
                week[t-TRAIN-1]=p[t]>cap ? 'H' : 'L';
            }
            // Original merchant batches, with watches in product file order.
            const auto [it,added]=shops.emplace(seller,groups.size());
            if(added) groups.emplace_back();
            groups[it->second].push_back(week);
        }
        data.clear();
        product.clear();
    }
    void report() const {
        cout<<raw<<' '<<finished.size()<<' '<<anchors<<' '<<valid<<' '
            <<eligible<<' '<<shops.size()<<' '<<adjacent<<' '<<missing<<' '
            <<pairs<<' '<<episodes<<' '<<changedFee<<'\n';
        for(const auto& group:groups) {
            for(const auto& week:group) cout<<week<<' ';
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

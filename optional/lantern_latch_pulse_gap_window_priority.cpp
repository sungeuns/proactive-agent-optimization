// Research replay. The build prepends the pinned price parser in patrol_hour.cpp.
#include <random>
constexpr int DAY=86400, LIMIT=10800, N=3, K=6;
constexpr array<int,N> RATE{99,95,90};
enum Policy {CURRENT,CAUTIOUS,REMIND,HISTORY,RECORDER,DAILY_FIRST};
struct Metric {
    I attempts=0, duplicates=0, late=0, timely=0, strict=0, stable=0;
    void print() const {
        cout<<' '<<attempts<<' '<<duplicates<<' '<<late<<' '<<timely<<' '<<strict<<' '<<stable;
    }
};
struct Event {
    int first=-1;
    bool same=true, stable=false;
};
struct Intent {
    I cap=0;
    int origin=-1, before=-1, end=-1, repeat=-1, logged=-1, used=-1, claimed=-1;
    array<Event,K> trial{};
};
struct Daily {
    I entries=0, reads=0, reminderOnlyStable=0, historyOnlyStable=0;
    array<Metric,K> arm{};
};
struct Result {
    I registered=0, timely=0, strict=0, stable=0;
    void add(const Result& v) {
        registered+=v.registered;
        timely+=v.timely;
        strict+=v.strict;
        stable+=v.stable;
    }
    void print() const {
        cout<<' '<<registered<<' '<<timely<<' '<<strict<<' '<<stable;
    }
};
struct Unit {
    array<I,3> score{};
    array<Result,N> later{};
    void add(const Unit& v) {
        for(int j=0;j<3;++j) score[j]+=v.score[j];
        for(int j=0;j<N;++j) later[j].add(v.later[j]);
    }
};
struct Watch {
    Unit* unit;
    bool train;
    int flags,a,b,prior,readAt;
    I opening,previous,seen,publicLast,peak;
    array<Intent,N> intent{};
    Watch(Row row,Unit* u,bool train,int t,int a,int b):
        unit(u),train(train),flags(row.flags),a(a),b(b),prior(t),readAt(t),
        opening(row.total()),previous(opening),seen(opening),publicLast(opening),peak(opening) {
        if(train) ++unit->score[0];
        for(int i=0;i<N;++i) {
            intent[i].cap=opening*RATE[i]/100;
            if(!train) ++unit->later[i].registered;
        }
    }
};
bool live(int t,int start) {
    return t+1<start || t>=start+21600;
}

void summarize(const vector<const Unit*>& units,int grouping,int i) {
    Result known,cold;
    I active=0, gained=0, largest=0, unknown=0, peak=0;
    size_t positive=0;
    vector<const Unit*> order;
    for(auto u:units) {
        auto& eval=u->later[i];
        if(!u->score[0]) {cold.add(eval); ++unknown; continue;}
        order.push_back(u);
        known.add(eval);
        if(u->score[2]) {++positive;peak=max(peak,eval.strict);}
        active+=eval.registered>0;
        gained+=eval.strict>0;
        largest=max(largest,eval.strict);
    }
    auto n=order.size();
    cout<<"G "<<grouping<<' '<<RATE[i]<<' '<<n<<' '<<active<<' '<<gained<<' '<<largest<<' '<<unknown;
    cout<<' '<<positive<<' '<<peak;
    known.print(); cold.print(); cout<<'\n';
    for(int signal=0;signal<3;++signal) {
        sort(order.begin(),order.end(),[signal](auto a,auto b) {
            return a->score[signal]>b->score[signal];
        });
        for(int percent:{1,5,10,0}) {
            size_t k=percent?(n*percent+99)/100:positive;
            I cutoff=k?order[k-1]->score[signal]:0, count=0, tied=0;
            Result above,edge;
            I success=0,border=0;
            for(auto u:order) {
                I value=u->score[signal];
                if(!k || value<cutoff) break;
                if(value==cutoff) {++tied;edge.add(u->later[i]);border+=u->later[i].strict>0;}
                else {++count;above.add(u->later[i]);success+=u->later[i].strict>0;}
            }
            cout<<"S "<<grouping<<' '<<RATE[i]<<' '<<signal<<' '<<percent<<' '<<k
                <<' '<<cutoff<<' '<<count<<' '<<tied;
            cout<<' '<<success<<' '<<border;
            above.print(); edge.print(); cout<<'\n';
        }
    }
}
struct Panel {
    int year,first,end,at=-1,last=-1;
    string product;
    mt19937 rng;
    unordered_set<string> finished;
    unordered_map<string,Row> scan;
    vector<string> order;
    unordered_map<string,Watch> watches;
    unordered_map<string,Unit> sellers,local;
    vector<Unit> pairs;
    array<Daily,N> day{};
    I rows=0,within=0,scans=0,conflicts=0,invalid=0,registered=0,gaps=0,broken=0,adjacent=0;
    explicit Panel(int y):year(y),first(y==2014?16328:16658),end(y==2014?16412:16699),rng(y) {}

    void close(Watch& w,int i) {
        Intent& h=w.intent[i];
        if(h.origin<0) return;
        array<int,K> fresh{},strict{},stable{};
        for(int j=0;j<K;++j) {
            Event& event=h.trial[j];
            if(event.first<0) continue;
            Metric& result=day[i].arm[j];
            int t=event.first;
            if(t+1>h.origin+LIMIT) ++result.late;
            else {
                ++result.timely;
                fresh[j]=1;
                if(t+1<=h.before+LIMIT && h.end>=t+5) {
                    ++result.strict;
                    strict[j]=1;
                    if(event.stable) {++result.stable; stable[j]=1;}
                }
            }
        }
        ensure(h.trial[HISTORY].first==h.trial[RECORDER].first);
        for(const auto& arr:{fresh,strict,stable})
            ensure(arr[CAUTIOUS]<=arr[CURRENT] && arr[CURRENT]<=arr[HISTORY] &&
                   arr[CURRENT]<=arr[REMIND]);
        ensure(fresh[REMIND]<=fresh[HISTORY] && strict[REMIND]<=strict[HISTORY]);
        // A cooldown can defer a genuine recovery until its total settles.
        day[i].reminderOnlyStable+=stable[REMIND] && !stable[HISTORY];
        day[i].historyOnlyStable+=stable[HISTORY] && !stable[REMIND];
        if(!w.train) {
            auto& r=w.unit->later[i];
            r.timely+=fresh[HISTORY]-fresh[CURRENT];
            r.strict+=strict[HISTORY]-strict[CURRENT];
            r.stable+=stable[HISTORY]-stable[CURRENT];
        }
        h.origin=-1; h.trial={};
    }
    void stop(Watch& w) {
        for(int i=0;i<N;++i) close(w,i);
    }
    void stop() {
        for(auto& item:watches) stop(item.second);
        watches.clear();
    }
    void finishProduct() {
        stop();
        for(auto& [seller,u]:local) {
            sellers[seller].add(u);
            pairs.push_back(u);
        }
        local.clear();
    }
    void step(Watch& w,int t,I amount,bool firstHour) {
        ++adjacent;
        if(w.train) {
            w.unit->score[1]+=amount!=w.previous;
            w.peak=max(w.peak,amount);
            if(firstHour) {
                I left=max({I(1),w.opening*90/100,w.publicLast,amount});
                I right=min(w.opening*99/100,w.peak-1);
                w.unit->score[2]+=left<=right;
                w.publicLast=amount;w.peak=amount;
            }
        }
        bool read=firstHour && (live(t,w.a)||live(t,w.b));
        for(int i=0;i<N;++i) {
            auto& h=w.intent[i];
            auto& stats=day[i];
            stats.reads+=read;
            if(amount>h.cap) {close(w,i); h.logged=-1; continue;}
            // Recorder sees every valid scan even when dispatch is unavailable.
            if(w.previous>h.cap) h.logged=t;
            if(h.origin<0) {++stats.entries;h.before=w.prior;h.origin=t;}
            h.end=t;
            for(auto& e:h.trial) {
                if(e.first<0 || e.stable) continue;
                if(amount!=w.previous) e.same=false;
                if(t>=e.first+5 && e.same) e.stable=true;
            }
            if(!read || t+1>=DAY) continue;
            auto request=[&](int arm) {
                auto& m=stats.arm[arm]; ++m.attempts;
                auto& e=h.trial[arm];
                if(e.first>=0) ++m.duplicates;
                else e.first=t;
            };
            // Only previously received prices and clocks for these three arms.
            bool crossed=w.seen>h.cap;
            if(crossed) {
                request(CURRENT);
                if(t+1<=w.readAt+LIMIT) request(CAUTIOUS);
            }
            if(crossed || (h.repeat>=0 && t>=h.repeat+3600)) {
                request(REMIND);
                h.repeat=t;
            }
            if(t+1<=h.origin+LIMIT && h.claimed!=h.origin) {
                if(h.claimed<0) request(DAILY_FIRST);
                request(HISTORY);h.claimed=h.origin;
            }
            ensure(h.logged>=0);
            if(t+1<=h.logged+LIMIT && h.used!=h.logged) {
                request(RECORDER); h.used=h.logged;
            }
        }
        if(read) {w.readAt=t;w.seen=amount;}
        w.prior=t; w.previous=amount;
    }
    void flush() {
        if(at<0) return;
        ++scans;
        int t=at%DAY;
        if(last<0 || at/DAY!=last/DAY) {
            stop();
            for(const auto& id:order) {
                Row r=scan.at(id);
                if(!r.usable()){++invalid;continue;}
                ++registered;
                int a=rng()%64801;
                int b=rng()%64801;
                watches.emplace(id,Watch(r,&local[id],at/DAY<first+14,t,a,b));
            }
        } else if(at-last>1800) {
            gaps+=watches.size();
            stop();
        } else {
            ensure(at>last);
            for(auto it=watches.begin();it!=watches.end();) {
                auto obs=scan.find(it->first);
                auto& w=it->second;
                if(obs==scan.end() || !obs->second.usable() || obs->second.flags!=w.flags) {
                    stop(w); ++broken; it=watches.erase(it);
                } else {
                    step(w,t,obs->second.total(),at/3600!=last/3600);
                    ++it;
                }
            }
        }
        last=at; at=-1; order.clear(); scan.clear();
    }
    void consume(const Fields& f) {
        ++rows;
        int time=integer(f[1]);
        ensure(time>0);
        if(time/DAY<first || time/DAY>end) return;
        ++within;
        if(f[0]!=product) {
            flush(); finishProduct(); last=-1;
            product=string(f[0]);
            ensure(!product.empty() && finished.insert(product).second);
        }
        if(time!=at) {
            flush(); at=time;
        }
        ensure(!f[2].empty());
        const Row row{cents(f[3]),cents(f[7]),pairFlags(f[12],f[13])};
        auto [it,ok]=scan.emplace(string(f[2]),row);
        if(ok) order.push_back(it->first);
        else if(!(it->second==row)) {it->second=Row{}; ++conflicts;}
    }
    void report() {
        flush();finishProduct();
        cout<<"Y "<<year<<' '<<rows<<' '<<within<<' '<<finished.size()<<' '<<scans
            <<' '<<conflicts<<' '<<invalid<<' '<<registered<<' '<<gaps<<' '<<broken<<' '<<adjacent<<'\n';
        vector<const Unit*> merchants,products;
        for(const auto& pair:sellers) merchants.push_back(&pair.second);
        for(const auto& unit:pairs) products.push_back(&unit);
        for(int i=0;i<N;++i) {
            cout<<"A "<<RATE[i]<<' '<<day[i].entries<<' '<<day[i].reads
                <<' '<<day[i].reminderOnlyStable<<' '<<day[i].historyOnlyStable;
            for(const auto& m:day[i].arm) m.print();
            cout<<'\n';
            summarize(merchants,0,i);
            summarize(products,1,i);
        }
    }
};
int main() {
    ios::sync_with_stdio(false);
    cin.tie(nullptr);
    Panel early(2014),late(2015);
    string line;
    while(getline(cin,line)) {
        if(!line.empty() && line.back()=='\r') line.pop_back();
        string_view rest(line);
        Fields fields{};
        int width=0;
        while(true) {
            ensure(width<16);
            auto pos=rest.find('\t');
            fields[width++]=rest.substr(0,pos);
            if(pos==string_view::npos) break;
            rest.remove_prefix(pos+1);
        }
        ensure(width==14 || width==16);
        (width==14?early:late).consume(fields);
    }
    ensure(cin.eof());
    early.report(); late.report();
}

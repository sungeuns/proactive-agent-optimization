// Prepend the pinned monetary parser from patrol_hour.cpp. Keep one scan in memory.
#include <random>
#include <limits>
constexpr int DAY=86400,HORIZON=10800;
constexpr int ARMS=6;
struct Arm {
    I last=0;
    int current=-1, history=-1;
};
struct Watch {
    I limit, priorLow=0;
    int flags, a, b, prior, entry=-1, before=-1, lastLow=-1, number=0;
    array<Arm,ARMS> arm{};
    Watch(Row r, int t, int x, int y):limit(r.total()*95/100), flags(r.flags),a(x),b(y),prior(t) {
        for(auto& v:arm) v.last=r.total();
    }
};
bool live(int t,int start) {
    return t+1<start || t>=start+21600;
}
struct Record {
    I count=0, current=0, history=0, guardedCurrent=0, guardedHistory=0, reads=0;
    void update(Arm& arm, const Watch& w) {
        auto guarded=[&](int t){return t>=0 && t+1<=w.before+HORIZON && w.lastLow-t>=5;};
        ++count;
        current+=arm.current>=0;
        history+=arm.history>=0;
        guardedCurrent+=guarded(arm.current);
        guardedHistory+=guarded(arm.history);
    }
    void report() const {
        cout<<' '<<count<<' '<<current<<' '<<history<<' '<<guardedCurrent<<' '<<guardedHistory;
    }
};
struct Panel {
    int year,first,end,at=-1,last=-1;
    string product;
    mt19937 rng;
    unordered_set<string> finished;
    unordered_map<string,Row> scan;
    vector<string> order;
    unordered_map<string,Watch> watches;
    I rows=0,within=0,scans=0,conflicts=0,invalid=0,registered=0,gaps=0,broken=0,adjacent=0;
    I identical=0,repeat=0,entries=0,single=0;
    array<Record,ARMS> all{},again{};
    explicit Panel(int y):year(y),first(y==2014?16328:16658),end(y==2014?16412:16699),rng(y) {}
    void close(Watch& w) {
        if(w.entry<0) return;
        single+=(w.entry==w.lastLow);
        for(int i=0;i<ARMS;++i) {
            all[i].update(w.arm[i],w);
            if(w.number>1) again[i].update(w.arm[i],w);
            w.arm[i].current=w.arm[i].history=-1;
        }
        w.entry=-1;
    }
    void stop() {
        for(auto& item:watches) close(item.second);
        watches.clear();
    }
    void step(Watch& w, int t, I amount,bool firstHour) {
        ++adjacent;
        bool low=amount<=w.limit;
        if(!low) close(w);
        else {
            if(w.entry<0) {
                ++entries;
                ++w.number;
                repeat+=w.number>1;
                identical+=(w.number>1 && amount==w.priorLow);
                w.before=w.prior;
                w.entry=t;
            }
            w.lastLow=t;
            w.priorLow=amount;
        }
        w.prior=t;
        bool primary=live(t,w.a),either=primary || live(t,w.b);
        for(int i=0;i<ARMS;++i) {
            if((i>=3 && !firstHour) || (i%3==1 && !primary) || (i%3==2 && !either)) continue;
            auto& z=w.arm[i];
            ++all[i].reads;
            if(low && t+1<DAY && t+1<=w.entry+HORIZON) {
                if(z.history<0) z.history=t;
                if(z.current<0 && z.last>w.limit) z.current=t;
            }
            z.last=amount;
        }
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
                watches.emplace(id,Watch(r,t,a,b));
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
                    close(w); ++broken; it=watches.erase(it);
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
            flush(); stop(); last=-1;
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
        flush(); stop();
        cout<<year<<' '<<rows<<' '<<within<<' '<<finished.size()<<' '<<scans<<' '<<conflicts
        <<' '<<invalid<<' '<<registered<<' '<<gaps<<' '<<broken<<' '<<adjacent
        <<' '<<entries<<' '<<repeat<<' '<<identical<<' '<<single<<'\n';
        for(int i=0;i<ARMS;++i){
            cout<<i<<' '<<all[i].reads;
            all[i].report(); again[i].report();
            cout<<'\n';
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

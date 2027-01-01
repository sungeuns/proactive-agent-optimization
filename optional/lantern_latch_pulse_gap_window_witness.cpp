// Offline sensitivity study. The build prepends the pinned patrol_hour.cpp parser.
// Registration, day boundaries and seeded display outages match priority.cpp.
#include <random>
constexpr int DAY=86400, AGE=10800;
constexpr array<int,3> RATE{99,95,90};
constexpr array<int,2> GAP{3600,21600};
enum Sampling { ENDS, FIRST_RECENT, LAST, HALF, QUARTER, FIVE, ALL, K };
struct Point {int t; I amount;};
struct Watch {int flags,a,b; vector<Point> path;};
struct Score {
    I attempts=0, late=0, strict=0, stable=0, hidden=0, hiddenStrict=0;
    void add(bool recent,bool confirmed,bool same,bool extra) {
        ++attempts; late+=!recent; strict+=confirmed; stable+=same;
        hidden+=extra; hiddenStrict+=extra && confirmed;
    }
    void print() const {
        cout<<' '<<attempts<<' '<<late<<' '<<strict<<' '<<stable<<' '<<hidden<<' '<<hiddenStrict;
    }
};
struct Counts {
    I entries=0, reads=0;
    array<I,K> saved{};
    array<Score,K> inferred{},proven{};
    void print() const {
        cout<<' '<<entries<<' '<<reads;
        for(int j=0;j<K;++j) {
            cout<<' '<<saved[j];
            inferred[j].print(); proven[j].print();
        }
        cout<<'\n';
    }
};
bool live(int t,int start) {return t+1<start || t>=start+21600;}
int keep(const vector<Point>& p,int j,int a,int b,int cutoff) {
    if(j==a || j==b) return (1<<K)-1;
    int mask=1<<ALL;
    if(p[j].t>=cutoff && p[j-1].t<cutoff) mask|=1<<FIRST_RECENT;
    if(j==b-1) mask|=1<<LAST;
    for(auto [dt,arm]:{pair{1800,HALF},pair{900,QUARTER},pair{300,FIVE}})
        if(p[j].t/dt!=p[j-1].t/dt) mask|=1<<arm;
    return mask;
}

// Only observations through b can trigger the decision. Future observations
// are used exclusively to grade the support for an unchanged quote.
void compare(const vector<Point>& p,int a,int b,I cap,Counts& d) {
    ++d.reads;
    if(p[b].t+1>=DAY) return;
    const int cutoff=p[b].t+1-AGE;
    array<int,K> high{},low{};
    high.fill(-1); low.fill(-1);
    for(int j=a;j<=b;++j) {
        int mask=keep(p,j,a,b,cutoff);
        for(int arm=0;arm<K;++arm) if(mask & (1<<arm)) {
            d.saved[arm]+=a<j && j<b;
            if(p[j].amount>cap) {high[arm]=j;low[arm]=-1;}
            else if(low[arm]<0) low[arm]=j;
        }
    }
    if(p[b].amount>cap || high[ALL]<0) return;
    ensure(low[ALL]==high[ALL]+1);
    const bool recent=p[low[ALL]].t>=cutoff, extra=p[a].amount<=cap;
    bool support=false, same=true;
    for(int j=b+1;j<int(p.size()) && p[j].amount<=cap;++j) {
        same &= p[j].amount==p[b].amount;
        if(p[j].t>=p[b].t+5) {support=true;break;}
    }
    bool confirmed=support && p[high[ALL]].t>=cutoff;
    for(int k=0;k<K;++k) {
        if(high[k]<0) continue;
        ensure(high[k]<low[k] && low[k]<=b);
        if(p[low[k]].t>=cutoff) d.inferred[k].add(recent,confirmed,confirmed && same,extra);
        if(p[high[k]].t>=cutoff) {
            ensure(recent);
            d.proven[k].add(recent,confirmed,confirmed && same,extra);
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
    array<array<Counts,3>,2> data{};
    I rows=0,within=0,scans=0,conflicts=0,invalid=0,registered=0,gaps=0,broken=0,adjacent=0;
    explicit Panel(int y):year(y),first(y==2014?16328:16658),end(y==2014?16412:16699),rng(y) {}

    void stop(const Watch& w) {
        const auto& p=w.path;
        for(int i=0;i<3;++i) {
            I cap=p.front().amount*RATE[i]/100;
            array<int,2> from{};
            for(int j=1;j<int(p.size());++j) {
                int t=p[j].t;
                for(int k=0;k<2;++k) {
                    auto& d=data[k][i];
                    d.entries+=p[j-1].amount>cap && p[j].amount<=cap;
                    if(t/GAP[k]==p[j-1].t/GAP[k] || !(live(t,w.a)||live(t,w.b))) continue;
                    compare(p,from[k],j,cap,d);
                    from[k]=j;
                }
            }
        }
    }
    void stop() {
        for(auto& [id,w]:watches) stop(w);
        watches.clear();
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
                watches.emplace(id,Watch{r.flags,a,b,{{t,r.total()}}});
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
                    ++adjacent; w.path.push_back({t,obs->second.total()});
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
        flush();stop();
        cout<<"Y "<<year<<' '<<rows<<' '<<within<<' '<<finished.size()<<' '<<scans
            <<' '<<conflicts<<' '<<invalid<<' '<<registered<<' '<<gaps<<' '<<broken<<' '<<adjacent<<'\n';
        for(int k=0;k<2;++k) for(int i=0;i<3;++i) {
            cout<<GAP[k]<<' '<<RATE[i];
            data[k][i].print();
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

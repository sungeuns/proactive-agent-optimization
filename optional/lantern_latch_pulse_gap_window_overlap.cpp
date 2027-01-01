// Shared rolling evidence. The build adds the pinned patrol_hour.cpp parser.
// Registration and outages match the preceding witness replay for both years.
#include <random>
constexpr int DAY=86400, AGE=10800;
constexpr array<int,3> RATE{99,95,90};
constexpr array<int,3> GAP{3600,1800,900};
enum Arm { CURRENT, ROLLING, GATED, SUFFIX, RISES, EXACT, OLD, NEW=OLD+4, K=NEW+4 };
struct Point {int t; I amount;};
struct Watch {int flags,a,b; vector<Point> path;};
bool live(int t,int start) {return t+1<start || t>=start+21600;}

struct Cost {
    I pairs=0;
    int maximum=0;
    array<I,6> bins{};
    void add(int n) {
        pairs+=n;
        maximum=max(maximum,n);
        ++bins[min(n,5)];
    }
    void print() const {
        cout<<' '<<pairs<<' '<<maximum;
        for(I value:bins) cout<<' '<<value;
    }
};
struct Score {
    I attempts=0, duplicates=0, strict=0, stable=0, hidden=0, hiddenStrict=0;
    void add(bool duplicate,bool confirmed,bool same,bool extra) {
        ++attempts;
        if(duplicate) {++duplicates;return;}
        strict+=confirmed; stable+=confirmed && same;
        hidden+=extra; hiddenStrict+=extra && confirmed;
    }
    void print() const {
        cout<<' '<<attempts<<' '<<duplicates<<' '<<attempts-duplicates
            <<' '<<strict<<' '<<stable<<' '<<hidden<<' '<<hiddenStrict;
    }
};
struct Counts {
    I reads=0;
    Cost raw,suffix,rises;
    array<I,3> entries{};
    array<array<Score,K>,3> arms{};
    void print() const {
        cout<<' '<<reads;
        raw.print(); suffix.print(); rises.print();
        for(int i=0;i<3;++i) {
            cout<<' '<<entries[i];
            for(const auto& a:arms[i]) a.print();
        }
        cout<<'\n';
    }
};
struct Peak {int index;bool rising;};
struct Summary {
    // Reverse chronological to simplify construction. The last item in
    // this internal vector is the oldest maximum, with ties taken late.
    vector<Peak> peaks;
    int begin=0, risingCount=0;
    void publish(const vector<Point>& p,int q,int start) {
        peaks.clear();
        begin=start; risingCount=0;
        I high=p[q].amount;
        for(int j=q-1;j>=start;--j) {
            if(p[j].amount<=high) continue;
            high=p[j].amount;
            int first=j;
            while(first>start && p[first-1].amount==high) --first;
            // At the left boundary a falling plateau can itself be the
            // only proof for a device that read before this window.
            bool rise=first==start || p[first-1].amount<high;
            peaks.push_back({j,rise});
            risingCount+=rise;
        }
    }
};
struct Agent {
    int last=0;
    array<int,3> episode{-1,-1,-1};
};
void readAt(const vector<Point>& p,int q,const Summary& packet,Agent& agent,Counts& d) {
    ++d.reads;
    const int n=int(packet.peaks.size());
    d.raw.add(q-packet.begin);
    d.suffix.add(n);
    d.rises.add(packet.risingCount);
    const int previous=agent.last;
    agent.last=q;
    if(n==0 || p[q].t+1>=DAY) return;
    for(int i=0;i<3;++i) {
        const I cap=p.front().amount*RATE[i]/100;
        if(p[q].amount>cap) continue;
        // Independently label the latest low run using all recent observations.
        int above=q-1;
        while(above>=packet.begin && p[above].amount<=cap) --above;
        const auto& peaks=packet.peaks;
        const bool rolling=p[peaks.back().index].amount>cap;
        ensure(rolling==(above>=packet.begin));
        if(!rolling) continue;
        bool duplicate=agent.episode[i]==above;
        agent.episode[i]=above;
        const bool hidden=p[previous].amount<=cap;
        const bool prior=previous>=packet.begin && !hidden;
        array<bool,K> pick{};
        pick[CURRENT]=prior;
        pick[ROLLING]=true;
        pick[GATED]=prior || peaks.back().index>=previous;
        pick[EXACT]=above>=previous;
        pick[RISES]=prior;
        for(int m=0;m<4;++m) pick[OLD+m]=pick[NEW+m]=prior;
        for(int j=0;j<n;++j) {
            const auto& pair=peaks[j];
            if(pair.index<previous || p[pair.index].amount<=cap) continue;
            pick[SUFFIX]=true;
            pick[RISES]|=pair.rising;
            for(int m=0;m<4;++m) {
                pick[OLD+m]|=j>=n-(m+1);
                pick[NEW+m]|=j<=m;
            }
        }
        ensure(pick[EXACT]==!duplicate && pick[SUFFIX]==pick[EXACT]);
        ensure(pick[RISES]==pick[EXACT] && pick[GATED]==pick[OLD]);
        // Only the grader sees prices after q.
        bool support=false, same=true;
        for(int j=q+1;j<int(p.size()) && p[j].amount<=cap;++j) {
            same &= p[j].amount==p[q].amount;
            if(p[j].t>=p[q].t+5) {support=true;break;}
        }
        for(int k=0;k<K;++k) {
            if(!pick[k]) continue;
            ensure(k==ROLLING || !duplicate);
            d.arms[i][k].add(duplicate,support,same,hidden);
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
    array<Counts,3> data{};
    Summary packet;
    I rows=0,within=0,scans=0,conflicts=0,invalid=0,registered=0,gaps=0,broken=0,adjacent=0;
    explicit Panel(int y):year(y),first(y==2014?16328:16658),end(y==2014?16412:16699),rng(y) {}

    void stop(const Watch& w) {
        const auto& p=w.path;
        array<Agent,3> agents{};
        int begin=0;
        for(int j=1;j<int(p.size());++j) {
            for(int i=0;i<3;++i) {
                const I cap=p.front().amount*RATE[i]/100;
                if(p[j-1].amount>cap && p[j].amount<=cap)
                    for(auto& d:data) ++d.entries[i];
            }
            const int t=p[j].t;
            if(!(live(t,w.a)||live(t,w.b))) continue;
            if(t/GAP.back()==p[j-1].t/GAP.back()) continue;
            while(p[begin].t<t+1-AGE) ++begin;
            packet.publish(p,j,begin);
            for(int k=0;k<3;++k)
                if(t/GAP[k]!=p[j-1].t/GAP[k]) readAt(p,j,packet,agents[k],data[k]);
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
        for(int k=0;k<3;++k) {
            cout<<GAP[k]; data[k].print();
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

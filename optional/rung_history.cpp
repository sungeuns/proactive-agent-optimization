// Daily scorer inserted into the pinned patrol_hour.cpp reader by rung_history.py.
// All tests use the same recorded unit price and non-negative shipping charge.
constexpr array<int,3> widths{10,100,500};
constexpr int none=25;
using Attempts=array<int,6+4*widths.size()>;

struct Result {
    I checks=0, timely=0, found=0, spentEarly=0;
    void count(int attempt,int visible) {
        if(attempt==none) return;
        ++checks;
        if(visible==none) return;
        if(attempt<visible) ++spentEarly;
        else {
            ++found;
            timely+=attempt==visible;
        }
    }
    void write() const {
        cout<<' '<<checks<<' '<<timely<<' '<<found<<' '<<spentEarly;
    }
};

I upper(I amount,int width) { return (amount+width-1)/width*width; }
struct Calendar {
    string name;
    int first, stride;
    I reachable=0, atOpen=0;
    array<Result,6+4*widths.size()> stats{};
    Calendar(string label,int t,int k):name(label),first(t),stride(k){}
    void score(const Day& d,const array<int,25>& changed,I goal,int left,int after) {
        Attempts tries;
        tries.fill(none);
        int prior=0, visible=none;
        // Observation 0 is the registration. The right endpoint of the
        // first eligible interval is a scoring cutoff, never a signal.
        for(int t=first;t<after;t+=stride) {
            if(t>=left && visible==none) visible=t;
            int prev=prior;
            prior=t;
            const I p=d[t].price, f=d[t].fee;
            if(p>goal) continue;
            auto attempt=[&](int index,bool yes) {
                if(yes && tries[index]==none) tries[index]=t;
            };
            attempt(0,true);
            attempt(1,f==0);
            attempt(2,p!=d[prev].price);
            attempt(3,changed[t]>prev);
            attempt(4,changed[t]>0 || p+d[0].fee<=goal);
            attempt(5,p+f<=goal);
            int i=6;
            for(int step:widths) {
                const I fee=upper(f,step), amount=upper(p+f,step);
                attempt(i++,p+fee<=goal);
                attempt(i++,p+max(I(0),fee-step+1)<=goal);
                attempt(i++,amount<=goal);
                attempt(i++,max(p,amount-step+1)<=goal);
            }
        }
        reachable+=visible!=none;
        atOpen+=visible!=none && visible==left;
        for(size_t i=0;i<stats.size();++i) stats[i].count(tries[i],visible);
    }
    void write(const string& prefix) const {
        cout<<prefix<<' '<<name<<' '<<reachable<<' '<<atOpen;
        for(const auto& s:stats) s.write();
        cout<<'\n';
    }
};

struct Goal {
    I size=0, excluded=0, firsts=0;
    array<Calendar,3> schedules{Calendar("always",1,1),Calendar("gap8",9,1),Calendar("every4",1,4)};
    void score(const Day& d,const array<int,25>& changed,I budget) {
        if(!budget) {++excluded; return;}
        ++size;
        if(none_of(d.begin()+1,d.end(),[&](const Row& r){return r.price<=budget;})) return;
        int left=1;
        while(left<=24 && d[left].total()>budget) ++left;
        int after=left;
        while(after<=24 && d[after].total()<=budget) ++after;
        firsts+=left<=24;
        for(auto& s:schedules) s.score(d,changed,budget,left,after);
    }
    void write(const string& prefix) const {
        cout<<prefix<<" counts "<<size<<' '<<excluded<<' '<<firsts<<'\n';
        for(const auto& s:schedules) s.write(prefix);
    }
};

struct Panel {
    I anchors=0, missing=0, invalid=0, changed=0, complete=0, absent=0;
    Goal cent,dollar;
    void score(const Day& d, const string&, int present) {
        ++anchors;
        absent+=25-present;
        if(present<25) { ++missing; return; }
        for(const Row& r:d) if(!r.usable()) { ++invalid; return; }
        for(const Row& r:d) if(r.flags!=d[0].flags) { ++changed; return; }
        ++complete;
        array<int,25> revision{};
        for(int t=1;t<=24;++t)
            revision[t]=d[t].fee==d[t-1].fee ? revision[t-1] : t;
        const I budget=d[0].total()*95/100;
        cent.score(d,revision,budget);
        dollar.score(d,revision,budget/100*100);
    }
    void finishItem() {}
    void write(const string& name) const {
        cout<<name<<" counts "<<anchors<<' '<<missing<<' '<<invalid<<' '<<changed<<' '
            <<complete<<' '<<absent<<'\n';
        cent.write(name+" cent");
        dollar.write(name+" dollar");
    }
};

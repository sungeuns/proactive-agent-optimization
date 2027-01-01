// The build imports the pinned input reader, day parser, clock and outages
// from the overlap study. This scorer uses the raw threshold runs directly.
constexpr array<int,5> LIMITS{2,4,8,16,33};

struct Outcomes {
    I total=0,strict=0,hidden=0,hiddenStrict=0,stable=0;
    void add(bool confirmed,bool extra,bool same) {
        ++total;
        strict+=confirmed;
        hidden+=extra;
        hiddenStrict+=extra && confirmed;
        stable+=confirmed && same;
    }
    void print() const {
        cout<<' '<<total<<' '<<strict<<' '<<hidden<<' '<<hiddenStrict<<' '<<stable;
    }
};
struct Loss {
    I gaps=0,halts=0,stopped=0;
    array<Outcomes,3> reset{},stop{};
    void print() const {
        cout<<' '<<gaps<<' '<<halts<<' '<<stopped;
        for(int i=0;i<3;++i) {
            reset[i].print();
            stop[i].print();
        }
    }
};
struct Counts {
    I reads=0;
    int distance=0;
    array<Outcomes,3> base{};
    array<Loss,5> losses{};
    void print() const {
        cout<<' '<<reads<<' '<<distance;
        for(const auto& row:base) row.print();
        for(const auto& row:losses) row.print();
        cout<<'\n';
    }
};
struct Device {
    int last=0;
    int worst=0;
};
void readPacket(const vector<Point>& p,int q,const array<int,3>& above,
                Device& device,Counts& counts) {
    ++counts.reads;
    const int previous=device.last;
    const int gap=q-previous;
    const int priorWorst=device.worst;
    device.last=q;
    device.worst=max(gap,priorWorst);
    counts.distance=max(counts.distance,gap);
    for(int l=0;l<5;++l) {
        auto& loss=counts.losses[l];
        const int limit=LIMITS[l];
        loss.gaps+=gap>=limit;
        loss.halts+=priorWorst<limit && gap>=limit;
        loss.stopped+=device.worst>=limit;
    }
    if(p[q].t+1>=DAY) return;
    for(int i=0;i<3;++i) {
        const int high=above[i];
        // above[i] includes q itself, so high==q rejects an over-budget q.
        if(high<previous || high==q || p[high].t<p[q].t+1-AGE) continue;
        const I cap=p.front().amount*RATE[i]/100;
        ensure(p[q].amount<=cap && p[high].amount>cap);
        bool confirmed=false,same=true;
        const bool hidden=p[previous].amount<=cap;
        for(int j=q+1;j<int(p.size()) && p[j].amount<=cap;++j) {
            same &= p[j].amount==p[q].amount;
            if(p[j].t>=p[q].t+5) {confirmed=true;break;}
        }
        counts.base[i].add(confirmed,hidden,same);
        for(int l=0;l<5;++l) {
            auto& loss=counts.losses[l];
            if(gap>=LIMITS[l]) loss.reset[i].add(confirmed,hidden,same);
            if(device.worst>=LIMITS[l]) loss.stop[i].add(confirmed,hidden,same);
        }
    }
}

void replay(const Watch& w,array<Counts,3>& data) {
    const auto& p=w.path;
    array<Device,3> device{};
    // Every day opens above all three relative thresholds.
    array<int,3> above{};
    for(int j=1;j<int(p.size());++j) {
        for(int i=0;i<3;++i)
            if(p[j].amount>p.front().amount*RATE[i]/100) above[i]=j;
        const int t=p[j].t;
        if(!live(t,w.a) && !live(t,w.b)) continue;
        for(int k=0;k<3;++k) {
            if(t/GAP[k]==p[j-1].t/GAP[k]) continue;
            readPacket(p,j,above,device[k],data[k]);
        }
    }
}

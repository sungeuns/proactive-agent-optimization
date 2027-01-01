// Post-hoc comparison. rung_endings.py supplies the unchanged hourly reader.
constexpr int methods=4;
struct Window {
    I low, high;
};
using Signals=array<Window,methods>;
using Timeline=array<Signals,25>;

Signals publish(const Row& row) {
    I total=row.total();
    I dollars=(total+99)/100*100;
    I ending=total/100*100+99;
    I combined=min(dollars,ending);
    I dimes=(total+9)/10*10;
    auto interval=[&](I top,I width) {
        return Window{max(row.price,top-width+1),top};
    };
    // The nearest 00/99 ceiling has a singleton at .00 and a
    // 99-cent-wide interval from .01 to .99 at every other total.
    return {interval(dollars,100),interval(ending,100),
            interval(combined,combined%100==0 ? 1 : 99),interval(dimes,10)};
}

struct Exposure {
    I observations=0, paid=0, ending00=0, ending99=0;
    array<I,methods> exact{}, charged{};
    void count(const Row& row,const Signals& signals) {
        ++observations;
        paid+=row.fee>0;
        ending00+=row.total()%100==0;
        ending99+=row.total()%100==99;
        for(int i=0;i<methods;++i) {
            auto s=signals[i];
            ensure(s.low<=row.total() && row.total()<=s.high);
            if(s.low==s.high) {
                ++exact[i];
                charged[i]+=row.fee>0;
            }
        }
    }
    void write(const string& tag) const {
        cout<<tag<<" exposure "<<observations<<' '<<paid<<' '<<ending00<<' '<<ending99;
        for(int i=0;i<methods;++i) cout<<' '<<exact[i]<<' '<<charged[i];
        cout<<'\n';
    }
};

struct Policy {
    I checks=0,timely=0,found=0,spentEarly=0;
    void write() const {cout<<' '<<checks<<' '<<timely<<' '<<found<<' '<<spentEarly;}
};
struct Schedule {
    string label;
    int offset,stride;
    I atOpen=0,reachable=0;
    array<Policy,2*methods> stats{};
    Schedule(string name,int t,int step):label(name),offset(t),stride(step){}
    void score(const Timeline& timeline,I budget,int first,int stop) {
        int visible=offset;
        while(visible<first) visible+=stride;
        bool accessible=visible<stop;
        atOpen+=accessible && visible==first;
        reachable+=accessible;
        array<bool,2*methods> spent{};
        for(int t=offset;t<stop;t+=stride) {
            for(int i=0;i<methods;++i) {
                auto s=timeline[t][i];
                for(int option:{0,1}) {
                    int j=2*i+option;
                    if(spent[j] || (option ? s.low : s.high)>budget) continue;
                    spent[j]=true;
                    ++stats[j].checks;
                    if(t>=first) {
                        ++stats[j].found;
                        stats[j].timely+=t==visible;
                    } else if(accessible) ++stats[j].spentEarly;
                }
            }
        }
    }
    void write(const string& tag) const {
        cout<<tag<<' '<<label<<' '<<atOpen<<' '<<reachable;
        for(const auto& s:stats) s.write();
        cout<<'\n';
    }
};

struct Panel {
    I anchors=0, missing=0, invalid=0, changed=0, complete=0, absent=0;
    I size=0, excluded=0, firsts=0;
    Exposure exposure;
    array<Schedule,3> schedules{Schedule("always",1,1),Schedule("gap8",9,1),Schedule("every4",1,4)};
    void score(const Day& d,const string&,int present) {
        ++anchors;
        absent+=25-present;
        if(present<25) {++missing;return;}
        for(const Row& r:d) if(!r.usable()) {++invalid;return;}
        for(const Row& r:d) if(r.flags!=d[0].flags) {++changed;return;}
        ++complete;
        Timeline timeline;
        for(int t=1;t<=24;++t) {
            timeline[t]=publish(d[t]);
            // Publication exposure includes unsold and unaffordable listings
            // across the entire day, even after the first interval closes.
            exposure.count(d[t],timeline[t]);
        }
        const I budget=d[0].total()*95/100;
        if(!budget) {++excluded;return;}
        ++size;
        if(none_of(d.begin()+1,d.end(),[&](const Row& r){return r.price<=budget;})) return;
        int first=1;
        while(first<=24 && d[first].total()>budget) ++first;
        int stop=first;
        while(stop<=24 && d[stop].total()<=budget) ++stop;
        firsts+=first<=24;
        for(auto& s:schedules) s.score(timeline,budget,first,stop);
    }
    void finishItem() {}
    void write(const string& tag) const {
        cout<<tag<<" counts "<<anchors<<' '<<missing<<' '<<invalid<<' '<<changed<<' '<<complete
            <<' '<<absent<<' '<<size<<' '<<excluded<<' '<<firsts<<'\n';
        exposure.write(tag);
        for(const auto& s:schedules) s.write(tag);
    }
};

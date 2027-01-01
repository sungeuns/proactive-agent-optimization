// Supplemental policy study for the same 168-hour complete panels.
using Notice=array<I,2>;
bool localFilter(Notice drop,I localLimit) {
    return drop[1]<=localLimit && localLimit<drop[0];
}
struct Wake {
    I sent=0,received=0,checks=0,summaries=0,baseline=0,hits=0,windows=0,delay=0;
    void emit(int offset,int method) const {
        cout<<"wake "<<offset<<' '<<method;
        for(I v:{sent,received,checks,summaries,baseline,hits,windows,delay}) cout<<' '<<v;
        cout<<'\n';
    }
};
struct WakeStudy {
    // Hourly, six-hour, daily, once, change, drop, local.
    // Then each loss phase alone, with daily, or with terminal repair.
    array<Wake,22> scores{};
    void replay(const Track& t,int seen,int end,I limit) {
        if(end-seen!=168) return;
        for(int method=0;method<int(scores.size());++method) {
            auto& c=scores[method];
            bool high=false,lastOutside=false;
            int start=-1,delivered=-1,drops=0;
            for(int at=seen+1;at<=end;++at) {
                I now=t[at].total(),before=t[at-1].total();
                bool outside=now>limit;
                if(before>limit && !outside) start=at;
                high|=outside;
                bool check=false,direct=false;
                if(method<4) {
                    constexpr array<int,4> intervals={1,6,24,168};
                    check=(at-seen)%intervals[method]==0;
                } else if(method==4 || method==5) {
                    check=method==4 ? before!=now : before>now;
                    c.sent+=check;
                    c.received+=check;
                } else {
                    if(before>now) {
                        ++c.sent;
                        bool lost=method>6 && drops%5==(method-7)%5;
                        ++drops;
                        if(!lost) {
                            ++c.received;
                            direct=localFilter(Notice{before,now},limit);
                        }
                    }
                    check=direct || (method>=12 && method<17 && (at-seen)%24==0)
                        || (method>=17 && at==end);
                }
                if(!check) continue;
                ++c.checks;
                // Local crossings are certified by a contemporaneous drop, no 'after'.
                c.summaries+=!direct && method!=0 && method!=4;
                c.baseline+=!outside && lastOutside;
                if(!outside && (direct || high)) {
                    ensure(start>delivered && start>seen);
                    c.delay+=at-start;
                    delivered=start;
                    ++c.hits;
                }
                lastOutside=outside;
                high=outside;
            }
            c.windows+=delivered>=0;
        }
    }
    void emit(int gap,int offset) const {
        if(gap==168) for(int i=0;i<int(scores.size());++i) scores[i].emit(offset,i);
    }
};

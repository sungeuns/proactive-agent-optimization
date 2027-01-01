// The frozen sampler provides Row, Hour, Track, Point and a source parser.
// No user budgets or next observations are part of the published summaries.
enum Read { None, Exact, Current, Pair, Public, Repeat, Poll };
enum Retry { NoEcho, Broadcast, NextPeak, NextTwo };
enum Loss { Clear, Isolated, Offline };
struct Config {
    string name;
    int cadence;
    Read read;
    bool onReturn=false;
    Retry retry=NoEcho;
};
struct Frame {
    bool dropped=false, crossing=false, outside=false, priorHigh=false;
    bool proof=false, twoHigh=false;
    int points=0, episode=0, start=0;
};
struct Replay {
    array<Frame,169> slot{};
    int first=0;
    Replay(const Track& t, int seen, I limit) {
        ensure(t[seen].total()<=limit && seen+168<int(t.size()));
        int left=seen;
        while(left && t[left-1].row.usable() && t[left-1].hour+1==t[left].hour
              && t[left-1].row.flags==t[left].row.flags) --left;
        vector<int> peaks;
        int episode=0,start=0;
        for(int j=left;j<=seen+168;++j) {
            I now=t[j].total();
            while(!peaks.empty() && t[peaks.back()].total()<=now) peaks.pop_back();
            peaks.push_back(j);
            if(j<=seen) continue;
            int k=j-seen;
            Frame& v=slot[k];
            v.dropped=t[j-1].total()>now;
            v.outside=now>limit;
            v.priorHigh=t[j-1].total()>limit;
            v.twoHigh=v.priorHigh || (k>1 && t[j-2].total()>limit);
            v.crossing=v.priorHigh && !v.outside;
            if(v.crossing) {
                if(!episode) first=k;
                ++episode;
                start=k;
            }
            v.episode=episode;
            v.start=start;
            auto expose=[&](int pos){
                int index=peaks[pos];
                ++v.points;
                v.proof|=index>seen && t[index].total()>limit;
            };
            int n=int(peaks.size()),skip=max(0,n-16);
            if(skip) expose(0);
            if(skip>1) expose(skip-1);
            for(int idx=skip;idx<n;++idx) expose(idx);
            ensure(v.points==min(n,18));
            ensure(!v.proof || v.outside || episode);
            ensure(!v.crossing || v.proof);
        }
    }
};
struct Stats {
    I watches=0,opportunities=0,signals=0,received=0,echo=0,echoReceived=0;
    I due=0,skipped=0,publicReads=0,checks=0,after=0,pairs=0;
    I instant=0,late=0,later=0,wrong=0,firstDelay=0,activeDelay=0;
    I hits=0,bySignal=0,byEcho=0,byRead=0;
    void write(const string& group, const string& key) const {
        cout<<"trial "<<group<<' '<<key;
        for(I v:{watches,opportunities,signals,received,echo,echoReceived,due,skipped,
                publicReads,checks,after,pairs,instant,late,later,wrong,firstDelay,
                activeDelay,hits,bySignal,byEcho,byRead}) cout<<' '<<v;
        cout<<'\n';
    }
    void run(const Replay& trial,const Config& cfg,Loss loss,int phase,int echoPhase) {
        ++watches;
        opportunities+=trial.first!=0;
        bool wasOff=false,learned=false,exactHigh=false;
        int sent=0;
        for(int k=1;k<=168;++k) {
            const auto& v=trial.slot[k];
            bool off=loss==Offline && ((k-1+phase)%20<4);
            bool scheduled=(cfg.cadence && k%cfg.cadence==0)
                || (cfg.onReturn && wasOff && !off);
            wasOff=off;
            bool primary=false,extra=false;
            if((cfg.retry==NextPeak || cfg.retry==NextTwo) && trial.slot[k-1].dropped) {
                ++echo;
                if(!off && !(loss==Isolated && (sent-1)%5==echoPhase)) {
                    ++echoReceived;
                    if(cfg.retry==NextPeak) {
                        pairs+=v.points;
                        extra=v.proof && !v.outside;
                    } else {
                        extra=v.twoHigh && !v.outside;
                    }
                }
            }
            if(v.dropped && cfg.read!=Poll) {
                ++signals;
                bool lost=off || (loss==Isolated && sent%5==phase);
                ++sent;
                if(!lost) {
                    ++received;
                    learned|=v.priorHigh;
                    if(cfg.retry==Broadcast) {
                        pairs+=v.points;
                        primary=v.proof && !v.outside;
                    } else primary=v.crossing;
                }
            }
            exactHigh|=v.outside;
            bool candidate=primary || extra;
            bool privateCheck=false;
            if(!candidate && scheduled) {
                ++due;
                if(off) {++skipped; continue;}
                switch(cfg.read) {
                    case None: ensure(false); break;
                    case Poll:
                        learned|=v.outside;
                        privateCheck=true;
                        candidate=learned && !v.outside;
                        break;
                    case Exact:
                        ++after;
                        privateCheck=true;
                        candidate=exactHigh && !v.outside;
                        break;
                    case Repeat:
                        ++publicReads;
                        candidate=!v.outside;
                        break;
                    case Public:
                    case Pair:
                    case Current:
                        ++publicReads;
                        learned|=v.outside;
                        if(cfg.read==Pair) learned|=v.priorHigh;
                        if(cfg.read==Public) {
                            pairs+=v.points;
                            learned|=v.proof;
                        }
                        candidate=learned && !v.outside;
                        break;
                }
            }
            if(privateCheck || candidate) ++checks;
            if(!candidate) continue;
            ensure(!off);
            if(!v.episode || v.outside) {
                ensure(cfg.read==Repeat);
                ++wrong;
                break;
            }
            ++hits;
            if(primary) ++bySignal;
            else if(extra) ++byEcho;
            else ++byRead;
            if(v.episode>1) ++later;
            else if(k>v.start) ++late;
            else ++instant;
            firstDelay+=k-trial.first;
            activeDelay+=k-v.start;
            break;
        }
    }
};
struct Setting {
    string group;
    Config cfg;
    Loss loss;
    int count;
    int second;
    Stats stats{};
    void run(const Replay& trial) {
        for(int i=0;i<count;++i) {
            int echoPhase=second==-2?i:second;
            if(second==5) {
                for(int j=0;j<5;++j) stats.run(trial,cfg,loss,i,j);
            } else stats.run(trial,cfg,loss,i,echoPhase);
        }
    }
};
struct Panel {
    I first=0,opportunities=0,complete=0;
    vector<Setting> variants;
    Panel() {
        variants.push_back({"clean",{"hourly",1,Poll},Clear,1,-1});
        variants.push_back({"clean",{"signal",0,None},Clear,1,-1});
        for(auto loss:{Isolated,Offline}) {
            string group=loss==Isolated?"loss":"burst";
            int count=loss==Isolated?5:20;
            auto add=[&](Config cfg) {variants.push_back({group,cfg,loss,count,-1});};
            add({"signal",0,None});
            add({"peakOnDrop",0,None,false,Broadcast});
            add({"repeat24",24,Repeat});
            for(int n:{1,6,24,168}) {
                string s=to_string(n);
                add({"after"+s,n,Exact});
                add({"current"+s,n,Current});
                add({"pair"+s,n,Pair});
                add({"public"+s,n,Public});
            }
            for(auto e:{NextPeak,NextTwo}) {
                Config cfg{e==NextPeak?"echoPeak":"echoTwo",0,None,false,e};
                add(cfg);
                if(loss==Isolated) {
                    variants.push_back({"coupled",cfg,loss,5,-2});
                    variants.push_back({"rotated",cfg,loss,5,5});
                }
            }
            if(loss==Offline) {
                add({"rejoinAfter",0,Exact,true});
                add({"rejoinCurrent",0,Current,true});
                add({"rejoinPair",0,Pair,true});
                add({"rejoinPublic",0,Public,true});
                add({"rejoin24Public",24,Public,true});
            }
        }
    }
    void item(const map<int,Hour>& data,int low,int high) {
        unordered_map<string,Track> sellers;
        for(const auto& [h,slot]:data) if(h/24>=low && h/24<=high)
            for(const auto& [s,r]:slot.sellers) sellers[s].push_back({h,r});
        for(const auto& kv:sellers) {
            const auto& t=kv.second;
            for(int i=0;i+192<int(t.size());++i) {
                if(t[i].hour%24 || t[i+192].hour!=t[i].hour+192) continue;
                bool ok=true;
                for(int j=i;j<=i+192;++j) {
                    if(!t[j].row.usable() || t[i].row.flags!=t[j].row.flags) {
                        ok=false;
                        break;
                    }
                }
                if(!ok) continue;
                ++complete;
                I limit=t[i].total()*95/100;
                int seen=i;
                while(seen<=i+24 && t[seen].total()>limit) ++seen;
                if(seen>i+24) continue;
                ++first;
                Replay trial(t,seen,limit);
                opportunities+=trial.first!=0;
                for(auto& v:variants) v.run(trial);
            }
        }
    }
    void write() const {
        cout<<"base "<<complete<<' '<<first<<' '<<opportunities<<'\n';
        for(const auto& v:variants) v.stats.write(v.group,v.cfg.name);
    }
};

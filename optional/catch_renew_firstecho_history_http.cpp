// Opaque drop notifications: receiving a wake and fetching an offer are separate.
enum HttpView { HExact, HPrice, HPeak };
enum Fault { Normal, Skip304, Recheck, FastRetry, HourRetry };
struct HttpConfig {
    const char *group,*method;
    HttpView view;
    Fault fault;
    int cadence;
    bool rejoin, echo;
    Loss loss;
    int rotations,repeat;
};
struct HttpRun {
    HttpConfig cfg;
    I watches=0,eligible=0,sent=0,received=0,resent=0,receivedEcho=0;
    I due=0,offline=0,publicReads=0,same=0,checks=0,disclosed=0;
    I failed=0,retries=0,skipped304=0,via304=0,sameHour=0;
    I instant=0,late=0,later=0,firstDelay=0,activeDelay=0,wrong=0;
    void run(const Replay& sim,const Track& t,int seen,int phase,int echoPhase) {
        ++watches;
        eligible+=sim.first!=0;
        int drops=0,lastRead=-1,rev=0,scheduled=-1;
        bool priorOff=false,above=false,firstFailure=true,exact=false;
        for(int k=1;k<=168;++k) {
            const auto& v=sim.slot[k];
            bool off=cfg.loss==Offline && (k-1+phase)%20<4;
            bool ping=false;
            if(cfg.echo && sim.slot[k-1].dropped) {
                ++resent;
                if(!off && !(cfg.loss==Isolated && (drops-1)%5==echoPhase)) {
                    ++receivedEcho;
                    ping=true;
                }
            }
            if(v.dropped) {
                ++sent;
                if(!off && !(cfg.loss==Isolated && drops%5==phase)) {
                    ++received;
                    ping=true;
                }
                ++drops;
            }
            bool timed=(cfg.cadence && k%cfg.cadence==0) || (cfg.rejoin && priorOff && !off);
            priorOff=off;
            if(timed) {
                ++due;
                offline+=off;
            }
            if(!(t[seen+k].row==t[seen+k-1].row)) ++rev;
            exact|=v.outside;
            if(off || (!ping && !timed && k!=scheduled)) continue;
            retries+=k==scheduled && !ping && !timed;
            for(int attempt=0;attempt<2;++attempt) {
                bool sameBody=false;
                if(cfg.view==HExact) {
                    ++disclosed;
                    ++checks;
                    if(!exact || v.outside) break;
                } else {
                    ++publicReads;
                    sameBody=lastRead==rev;
                    lastRead=rev;
                    same+=sameBody;
                    sameHour+=attempt;
                    if(sameBody && cfg.fault==Skip304) {
                        ++skipped304;
                        break;
                    }
                    above|=v.outside || (cfg.view==HPeak && v.proof);
                    if(!above || v.outside) break;
                    ++checks;
                }
                if(cfg.fault!=Normal && firstFailure) {
                    firstFailure=false;
                    ++failed;
                    if(cfg.fault==FastRetry) {++retries; continue;}
                    if(cfg.fault==HourRetry) scheduled=k+1;
                    break;
                }
                if(!v.episode || v.outside) {
                    ++wrong;
                    return;
                }
                via304+=sameBody;
                if(v.episode>1) ++later;
                else if(v.start<k) ++late;
                else ++instant;
                firstDelay+=k-sim.first;
                activeDelay+=k-v.start;
                return;
            }
        }
    }
    void play(const Replay& trial,const Track& t,int seen) {
        for(int i=0;i<cfg.rotations;++i) {
            for(int j=0;j<cfg.repeat;++j) {
                run(trial,t,seen,i,cfg.repeat==1?i:j);
            }
        }
    }
    void emit() const {
        cout<<"http "<<cfg.group<<' '<<cfg.method;
        for(I v:{watches,eligible,sent,received,resent,receivedEcho,due,offline,
                publicReads,same,checks,disclosed,failed,retries,skipped304,
                via304,sameHour,instant,late,later,firstDelay,activeDelay,wrong}) cout<<' '<<v;
        cout<<'\n';
    }
};
vector<HttpRun> http=CONFIGS;

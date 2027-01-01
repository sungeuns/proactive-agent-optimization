// Drop-in daily scorer for patrol_hour.cpp. The stream parser, tie handling,
// UTC hour selection and full/paper split are supplied by stamp_history.py.
struct Policy {
    I checks=0, timely=0, found=0;
    void print() const {cout<<' '<<checks<<' '<<timely<<' '<<found;}
};
struct Schedule {
    string name;
    int phase;
    vector<int> times;
    I atOpen=0, reachable=0, byChange=0, finalLost=0, scans=0;
    Policy price, changed, bit, reset, stamp, exact, edit;
    Schedule(string label,int h,int stride,int gap):name(label),phase(h) {
        for(int i=0;i<24;++i) {
            if(gap ? i<h || i>=h+gap : i%stride==h) times.push_back(i+1);
        }
    }
    void run(const Day& d, I goal, int first, int after, int lastEdit, const array<int,25>& generation,
             const array<int,25>& revision) {
        int prev=0;
        I cached[4]={d[0].fee,d[0].fee,d[0].fee,d[0].fee};
        bool online=false, update=false, done[4]={}, changeHit=false;
        Policy* policies[]={&bit,&reset,&stamp,&edit};
        for(int t:times) {
            if(t>=after) break;
            bool hit=t>=first;
            bool fresh=!online;
            scans+=fresh;
            if(hit) {
                online=true;
                atOpen+=t==first;
                update|=revision[t]==t;
            }
            bool gap=t>prev+1;
            bool dirty=generation[t]!=generation[t-1];
            if(dirty) cached[0]=-1;
            if(gap || dirty) cached[1]=-1;
            if(generation[t]!=generation[prev]) cached[2]=-1;
            if(gap ? revision[t]>prev : dirty) cached[3]=-1;
            if(d[t].price<=goal) {
                price.checks+=fresh;
                if(!changeHit && d[t].price!=d[prev].price) {
                    ++changed.checks;
                    if(hit) {
                        changeHit=true;
                        ++changed.found;
                        changed.timely+=fresh;
                    }
                }
                for(int j=0;j<4;++j) {
                    if(done[j] || (cached[j]>=0 && d[t].price+cached[j]>goal)) continue;
                    Policy& p=*policies[j];
                    ++p.checks;
                    cached[j]=d[t].fee;
                    if(hit) {
                        done[j]=true;
                        ++p.found;
                        p.timely+=fresh;
                    }
                }
            }
            prev=t;
        }
        reachable+=online;
        byChange+=update;
        finalLost+=online && !update && lastEdit<after;
        exact.checks+=online;
        exact.timely+=online;
        exact.found+=online;
        price.timely+=online;
        price.found+=online;
    }
    void write(const string& prefix, I skipped) const {
        cout<<prefix<<' '<<name<<' '<<phase<<' '<<atOpen<<' '<<reachable<<' '<<byChange<<' '
            <<finalLost<<' '<<scans+skipped*times.size();
        for(const Policy* p:{&price,&changed,&bit,&reset,&stamp,&exact,&edit}) p->print();
        cout<<'\n';
    }
};
struct Panel {
    I anchors=0, missing=0, invalid=0, changed=0, complete=0, absent=0, skipped=0, hits=0;
    vector<Schedule> schedules;
    Panel() {
        schedules.emplace_back("always",0,1,0);
        for(int k:{1,4,8,12})
            for(int i=0;i<=24-k;i++) schedules.emplace_back("gap"+to_string(k),i,1,k);
        for(int k:{2,4,6})
            for(int i=0;i<k;i++) schedules.emplace_back("every"+to_string(k),i,k,0);
    }
    void score(const Day& d, const string&, int present) {
        ++anchors;
        absent+=25-present;
        if(present<25) { ++missing; return; }
        for(const Row& r:d) if(!r.usable()) { ++invalid; return; }
        for(const Row& r:d) if(r.flags!=d[0].flags) { ++changed; return; }
        ++complete;
        I goal=d[0].total()*95/100;
        // No policy checks a product whose unit price alone always exceeds
        // the ceiling. Still count these days in the per-product denominator.
        if(none_of(d.begin()+1,d.end(),[&](const Row& r){return r.price<=goal;})) {
            ++skipped;
            return;
        }
        int first=1;
        while(first<=24 && d[first].total()>goal) ++first;
        int after=first;
        while(after<=24 && d[after].total()<=goal) ++after;
        hits+=first<=24;
        array<int,25> generation{},revision{};
        for(int t=1;t<=24;t++) {
            generation[t]=generation[t-1]+(d[t].fee!=d[t-1].fee);
            revision[t]=d[t]==d[t-1] ? revision[t-1] : t;
        }
        for(auto& s:schedules) s.run(d,goal,first,after,revision[24],generation,revision);
    }
    void finishItem() {}
    void write(const string& name) const {
        cout<<name<<" counts "<<anchors<<' '<<missing<<' '<<invalid<<' '<<changed<<' '
            <<complete<<' '<<absent<<' '<<skipped<<' '<<hits<<'\n';
        for(const auto& s:schedules) s.write(name,skipped);
    }
};

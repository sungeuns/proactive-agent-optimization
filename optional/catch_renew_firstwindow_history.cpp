// Included between the frozen Patrol Hour and Source definitions.
struct Point {
    int hour;
    Row row;
    I total() const { return row.total(); }
};
using Track=vector<Point>;
using Peak=pair<I,int>;  // Latest wins a tie, position is local to this item/seller.
struct Tree {
    vector<Peak> tree;
    int base=1;
    explicit Tree(const Track& t) {
        while (base<int(t.size())) base*=2;
        tree.resize(2*base);
        for(int i=0; i<int(t.size()); ++i) tree[base+i]={t[i].total(),i};
        for(int i=base-1; i>0; --i) tree[i]=max(tree[2*i],tree[2*i+1]);
    }
    Peak query(int seen,int end,I& reads) const {
        // [left,right) represents (seen,end]. Queries only touch completed nodes.
        int left=base+seen+1,right=base+end+1;
        Peak result{};
        while(left<right) {
            if(left%2) { result=max(result,tree[left++]); ++reads; }
            if(right%2) { result=max(result,tree[--right]); ++reads; }
            left/=2; right/=2;
        }
        return result;
    }
};
struct Journal {
    array<vector<int>,3> peaks;
    vector<int> edits;
    int first=0,lostAt=-1;
    I lostTotal=0;
    void add(const Track& t,int now) {
        I total=t[now].total();
        if(total>=lostTotal) { lostAt=-1; lostTotal=0; }
        if(!edits.empty() && t[edits.back()].total()==total) edits.pop_back();
        edits.push_back(now);
        if(edits.size()>16) edits.erase(edits.begin());
        for(int m=0;m<3;++m) {
            auto& v=peaks[m];
            while(!v.empty() && t[v.back()].total()<=total) v.pop_back();
            v.push_back(now);
            if(v.size()<=16) continue;
            int discard=m;
            if(m==0) {
                lostAt=max(lostAt,v.front());
                lostTotal=max(lostTotal,t[v.front()].total());
            }
            if(m==2) {
                auto cost=[&](int k) {
                    return (v[k]-(k?v[k-1]:first-1))*(t[v[k]].total()-t[v[k+1]].total());
                };
                discard=0;
                for(int k=1;k<16;++k) if(cost(k)<cost(discard)) discard=k;
            }
            v.erase(v.begin()+discard);
        }
    }
};
struct Exposure {
    I anchors=0,missing=0,invalid=0,changed=0,complete=0;
};
struct Cell {
    I first=0,out=0,expired=0,live=0,raw=0,changes=0,changeRows=0;
    I wide=0,wrong=0,checked=0,exact=0,reads=0,asks=0,askReads=0,hybrid=0;
    array<I,3> hits{},rows{};
    unordered_set<string> shops,missShops;
    I products=0,missProducts=0,last=-1,lastMiss=-1;
    void score(const Track& t,const Tree& tree,const Journal& log,int seen,int end,
               I limit,I product,const string& seller) {
        ++first;
        bool over=false,returned=false;
        Peak oracle{};
        for(int j=seen+1;j<=end;++j) {
            if(t[j].total()>limit) over=true;
            else if(over) returned=true;
            oracle=max(oracle,Peak{t[j].total(),j});
        }
        I read=0;
        auto high=tree.query(seen,end,read);
        ensure(high==oracle && high.second>seen && high.second<=end);
        reads+=read; // One query with each return, even if the current price is high.
        if(t[end].total()>limit) {
            ++out;
            expired+=returned;
            return;
        }
        live+=over;
        exact+=high.first>limit;
        I ignored=0;
        auto broad=tree.query(seen-t[seen].hour%24-1,end,ignored);
        ensure(broad.first>=high.first);
        wide+=broad.first>limit;
        wrong+=broad.first>limit && !over;
        checked+=broad.first>limit && broad.second>seen;
        auto found=[&](const vector<int>& ids) {
            for(int i:ids) if(i>seen && t[i].total()>limit) return true;
            return false;
        };
        bool recent=false;
        for(int j=end-15;j<=end;++j) if(t[j].total()>limit) recent=true;
        raw+=recent;
        changes+=found(log.edits);
        changeRows+=log.edits.size()-1;
        bool a=found(log.peaks[0]);
        for(int m=0;m<3;++m) {
            bool ok=found(log.peaks[m]);
            ensure(!ok || over);
            hits[m]+=ok;
            rows[m]+=log.peaks[m].size()-1;
        }
        bool ask=!a && log.lostAt>seen && log.lostTotal>limit;
        asks+=ask;
        if(ask) askReads+=read;
        bool recover=a || (ask && high.first>limit);
        ensure(recover==over);
        hybrid+=recover;
        if(!over) return;
        shops.insert(seller);
        if(last!=product) { ++products; last=product; }
        if(a) return;
        missShops.insert(seller);
        if(lastMiss!=product) { ++missProducts; lastMiss=product; }
    }
    void write(int gap,int offset) const {
        cout<<"cell "<<gap<<' '<<offset;
        for(I v:{first,out,expired,live,raw,changes,changeRows,wide,wrong,checked,
                 exact,reads,asks,askReads,hybrid,products,I(shops.size()),
                 missProducts,I(missShops.size())}) cout<<' '<<v;
        for(I v:hits) cout<<' '<<v;
        for(I v:rows) cout<<' '<<v;
        cout<<'\n';
    }
};
constexpr array<int,3> gaps={48,168,336},offsets={5,1,0};
struct Request {
    int seen;
    I limit;
    Cell* cell;
};
struct Panel {
    array<Exposure,3> sizes{};
    array<array<Cell,3>,3> cells{};
    I product=0;
    void track(const Track& t,const string& seller,int high) {
        int n=int(t.size());
        vector<vector<Request>> requests;
        for(int i=0;i<n;++i) {
            if(t[i].hour%24) continue;
            for(int g=0;g<3;++g) {
                int len=24+gaps[g];
                if((t[i].hour+len)/24>high) continue;
                auto& exposure=sizes[g];
                ++exposure.anchors;
                if(i+len>=n || t[i+len].hour!=t[i].hour+len) {
                    ++exposure.missing;
                    continue;
                }
                bool invalid=false,changed=false;
                for(int j=i;j<=i+len;++j) {
                    invalid|=!t[j].row.usable();
                    changed|=t[j].row.flags!=t[i].row.flags;
                }
                if(invalid) { ++exposure.invalid; continue; }
                if(changed) { ++exposure.changed; continue; }
                ++exposure.complete;
                for(int k=0;k<3;++k) {
                    I limit=t[i].total()*(100-offsets[k])/100;
                    int seen=i;
                    while(seen<=i+24 && t[seen].total()>limit) ++seen;
                    if(seen>i+24) continue;
                    if(requests.empty()) requests.resize(n);
                    requests[seen+gaps[g]].push_back({seen,limit,&cells[g][k]});
                }
            }
        }
        if(requests.empty()) return;
        Tree tree(t);
        Journal log;
        for(int j=0;j<n;++j) {
            if(!t[j].row.usable()) continue;
            if(j==0 || !t[j-1].row.usable() || t[j].row.flags!=t[j-1].row.flags ||
               t[j-1].hour+1!=t[j].hour) {
                log=Journal{};
                log.first=j;
            }
            log.add(t,j);
            for(const auto& q:requests[j]) {
                ensure(q.seen>=log.first && j-q.seen>=16);
                q.cell->score(t,tree,log,q.seen,j,q.limit,product,seller);
            }
        }
    }
    void item(const map<int,Hour>& data,int low,int high) {
        ++product;
        unordered_map<string,Track> sellers;
        for(const auto& [h,slot]:data) if(h/24>=low && h/24<=high)
            for(const auto& [s,r]:slot.sellers) sellers[s].push_back({h,r});
        for(const auto& [s,t]:sellers) track(t,s,high);
    }
    void write() const {
        for(int g=0;g<3;++g) {
            const auto& v=sizes[g];
            cout<<"size "<<gaps[g]<<' '<<v.anchors<<' '<<v.missing<<' '
                <<v.invalid<<' '<<v.changed<<' '<<v.complete<<'\n';
            for(int k=0;k<3;++k) cells[g][k].write(gaps[g],offsets[k]);
        }
    }
};

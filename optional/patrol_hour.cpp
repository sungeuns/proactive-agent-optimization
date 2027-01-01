// Offline research reducer. Read the two known TSV members, one per run.
// Keep only the first timestamp per product-hour. No row identifiers in output.
#include <algorithm>
#include <array>
#include <charconv>
#include <cstdint>
#include <iostream>
#include <map>
#include <stdexcept>
#include <string>
#include <string_view>
#include <unordered_map>
#include <unordered_set>
#include <vector>
using namespace std;

using I = int64_t;
using Fields = array<string_view,16>;
void ensure(bool x) {
    if (!x) throw runtime_error("Unexpected input or inconsistent panel");
}
int integer(string_view s) {
    int n;
    auto r = from_chars(s.data(), s.data()+s.size(), n);
    return r.ec == errc{} && r.ptr == s.data()+s.size() && n >= 0 ? n : -1;
}
I cents(string_view s) {
    if (s.empty() || s[0]=='-') return -1;
    const auto dot = s.find('.');
    int whole = integer(s.substr(0,dot));
    if (whole < 0) return -1;
    if (dot == string_view::npos) return I(whole)*100;
    auto part = s.substr(dot+1);
    int frac = integer(part);
    if (part.size()>2 || frac<0) return -1;
    return I(whole)*100 + (part.size()==1 ? frac*10 : frac);
}

struct Row {
    I price=-1, fee=-1;
    int flags=-1;
    I total() const { return price+fee; }
    bool usable() const {return price>0 && fee>=0 && flags>=0;}
    bool operator==(const Row& other) const {
        return price==other.price && fee==other.fee && flags==other.flags;
    }
};
int pairFlags(string_view a,string_view b) {
    if ((a!="yes" && a!="no") || (b!="yes" && b!="no")) return -1;
    return (a=="yes")*2 + (b=="yes");
}
using Day = array<Row,25>;

struct Outcomes {
    I hits=0, shipping=0, mixed=0, closed=0, single=0, wait=0;
    I markChecks=0, markHits=0, lowChecks=0, lowHits=0;
    I all=0, changed=0, changedHit=0, lag=0, lagHit=0;
    array<I,24> once{};
    map<int,vector<I>> schedule;
    unordered_map<string,I> shops;
    I item=0, products=0, topProduct=0, topShop=0;
    Outcomes() {
        for (auto k:{2,4,6,12}) schedule[k].resize(k);
    }
    void add(const Day& d, int discount, const string& seller) {
        const I goal=d[0].total()*(100-discount)/100;
        int left=1;
        while (left<=24 && d[left].total()>goal) ++left;
        int right=left;
        while (right<=24 && d[right].total()<=goal) ++right;
        if (left<=24) {
            ++hits;
            ++item;
            topShop=max(topShop,++shops[seller]);
            closed+=right<=24;
            single+=right==left+1 && right<=24;
            wait+=right>left+1;
            if (d[left].price==d[left-1].price) ++shipping;
            else if (d[left].fee!=d[left-1].fee) ++mixed;
            for(int h=left-1;h<right-1;++h) ++once[h];
            for(auto& [k,v]:schedule) {
                for(int h=left-1;h<min(right-1,left-1+k);++h) ++v[h%k];
            }
        }
        I mark=d[0].fee, low=d[0].total();
        bool success=false, guessed=false;
        for(int t=1;t<right;++t) {
            if (t<=left) {
                ++all;
                if(d[t].fee!=d[t-1].fee) mark=-1;
                if(d[t].price<=goal && (mark<0 || d[t].price+mark<=goal)) {
                    ++markChecks;
                    mark=d[t].fee;
                    markHits+=d[t].total()<=goal;
                }
                if(d[t].total()<low && d[t].price<=goal) {
                    ++lowChecks;
                    lowHits+=d[t].total()<=goal;
                }
                low=min(low,d[t].total());
            }
            if (!success && d[t].price<=goal && d[t].price!=d[t-1].price) {
                ++changed;
                if (t>=left) { ++changedHit; success=true; }
            }
            if (!guessed && d[t].price+d[t-1].fee<=goal) {
                ++lag;
                if(t>=left) { ++lagHit; guessed=true; }
            }
        }
    }
    void finishItem() {
        products+=item>0;
        topProduct=max(topProduct,item);
        item=0;
    }
    void write(string prefix) const {
        cout<<prefix<<" summary "<<hits<<' '<<shipping<<' '<<mixed<<' '<<closed<<' '
            <<single<<' '<<wait<<' '<<all<<' '<<changed<<' '<<changedHit<<' '<<lag<<' '
            <<lagHit<<' '<<products<<' '<<topProduct<<' '<<shops.size()<<' '<<topShop<<' '
            <<markChecks<<' '<<markHits<<' '<<lowChecks<<' '<<lowHits<<'\n';
        cout<<prefix<<" 24";
        for(auto x:once) cout<<' '<<x;
        cout<<'\n';
        for(const auto& [k,v]:schedule) {
            cout<<prefix<<' '<<k;
            for(auto x:v) cout<<' '<<x;
            cout<<'\n';
        }
    }
};

struct Panel {
    I changes=0, drops=0, lows=0, steps=0, shippingEdits=0;
    I anchors=0, incomplete=0, invalid=0, changed=0, complete=0;
    map<int,Outcomes> stats;
    Panel() {for(int z:{1,5,10}) stats.try_emplace(z);}
    void score(const Day& d,const string& seller, int present) {
        ++anchors;
        if(present<25) { ++incomplete; return; }
        for(const Row& r:d) if(!r.usable()) { ++invalid; return; }
        for(const Row& r:d) if(r.flags!=d[0].flags) { ++changed; return; }
        ++complete;
        I prevLow=d[0].total();
        for(int i=1;i<=24;++i) {
            const I amount=d[i].total();
            changes+=!(d[i]==d[i-1]);
            shippingEdits+=d[i].fee!=d[i-1].fee;
            drops+=amount<d[i-1].total();
            if (amount>=prevLow) continue;
            ++lows;
            for (auto k:{1,5,10}) {
                const I point=d[0].total()*(100-k)/100;
                if (amount<=point && point<prevLow) { ++steps; break; }
            }
            prevLow=amount;
        }
        for(auto& [k,x]:stats) x.add(d,k,seller);
    }
    void finishItem() {
        for(auto& p:stats) p.second.finishItem();
    }
    void write(string name) const {
        cout<<name<<" counts "<<anchors<<' '<<incomplete<<' '<<invalid<<' '<<changed
            <<' '<<complete<<' '<<changes<<' '<<drops<<' '<<lows<<' '<<steps<<' '<<shippingEdits<<'\n';
        for(const auto& [k,x]:stats) x.write(name+" "+to_string(k));
    }
};
struct Hour {
    int timestamp=0;
    unordered_map<string,Row> sellers;
};
struct Source {
    int low,high;
    Panel full, paper;
    I raw=0, invalid=0, dup=0, bad=0, hours=0, kept=0;
    int first=1000000, last=0;
    unordered_set<string> finished;
    map<int,Hour> data;
    string product;
    Source(int a,int b):low(a),high(b){}
    void close() {
        if(product.empty()) return;
        ensure(finished.insert(product).second);
        for(const auto& [h,slot]:data) {
            ++hours;
            kept+=slot.sellers.size();
            for(const auto& p:slot.sellers) invalid+=!p.second.usable();
            // Start only when the file contains at least one later reading of
            // this product on the target day. Missing seller rows stay missing.
            if(h%24!=23 || data.rbegin()->first<=h) continue;
            int day=h/24+1;
            auto iter=data.lower_bound(h+1);
            if(iter==data.end() || iter->first/24!=day) continue;
            array<const Hour*,25> view{};
            for(int t=1;t<=24;++t) {
                auto v=data.find(h+t);
                if(v!=data.end()) view[t]=&v->second;
            }
            for(const auto& [seller,r]:slot.sellers) {
                Day d{};
                d[0]=r;
                int present=1;
                for(int t=1;t<=24;++t) if(view[t]) {
                    const auto& sellers=view[t]->sellers;
                    auto p=sellers.find(seller);
                    if(p!=sellers.end()){d[t]=p->second;++present;}
                }
                full.score(d,seller,present);
                if(day>low && day<=high) paper.score(d,seller,present);
            }
        }
        full.finishItem();
        paper.finishItem();
        data.clear();
    }
    void read(const Fields& f) {
        ++raw;
        if(product!=f[0]) {
            close();
            product=string(f[0]);
            ensure(product.size() && !finished.count(product));
        }
        int epoch=integer(f[1]);
        ensure(epoch>0 && !f[2].empty());
        int h=epoch/3600;
        first=min(first,h/24);
        last=max(last,h/24);
        Hour& slot=data[h];
        if(slot.timestamp && slot.timestamp<epoch) return;
        if(slot.timestamp!=epoch){slot.timestamp=epoch;slot.sellers.clear();}
        const Row row{cents(f[3]),cents(f[7]),pairFlags(f[12],f[13])};
        auto [it,ok]=slot.sellers.emplace(string(f[2]),row);
        if(!ok) {
            ++dup;
            if(!(it->second==row)){++bad;it->second=Row{};}
        }
    }
};
int main(int argc,char**argv) {
    ios::sync_with_stdio(false);
    cin.tie(nullptr);
    ensure(argc==2 && (string(argv[1])=="1" || string(argv[1])=="2"));
    bool early=string(argv[1])=="1";
    Source s(early?16328:16658,early?16412:16699);
    string line;
    Fields f;
    I malformed=0;
    while(getline(cin,line)) {
        if(!line.empty() && line.back()=='\r') line.pop_back();
        int n=0;
        string_view rest(line);
        while(n<16) {
            auto sep=rest.find('\t');
            f[n++]=rest.substr(0,sep);
            if(sep==string_view::npos) break;
            rest.remove_prefix(sep+1);
            if(n==16) ++n;
        }
        if(n!=(early?14:16)) { ++malformed; continue; }
        s.read(f);
    }
    ensure(cin.eof());
    s.close();
    cout<<"source "<<s.raw<<' '<<malformed<<' '<<s.finished.size()<<' '<<s.first<<' '<<s.last<<' '
        <<s.hours<<' '<<s.kept<<' '<<s.invalid<<' '<<s.dup<<' '<<s.bad<<'\n';
    s.full.write("full");
    s.paper.write("paper");
}

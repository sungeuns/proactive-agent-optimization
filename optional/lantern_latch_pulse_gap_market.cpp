// Extend the frozen retail reducer's watch output in memory. The parent process
// consumes these figures directly over a pipe; the published file is aggregate.
template<class Slots, class Prices>
void market(const Slots& slots, const Prices& p, int train, int stop, int monday, I cap) {
    int pairs=0, afterGap=0, censored=0;
    bool active=false;
    for(int t=train+1;t<=stop;++t) {
        if(!p[t]) {
            censored+=active;
            active=false;
            continue;
        }
        pairs+=p[t-1]>0;
        afterGap+=!p[t-1] && p[t]<=cap;
        if(p[t]>cap) active=false;
        else if(p[t-1]>cap) active=true;
    }
    cout<<" ~ "<<pairs<<' '<<afterGap<<' '<<censored<<' '<<cap;
    for(int t=train+1;t<=stop;++t) {
        if(p[t] && p[t]<p[t-1])
            cout<<' '<<slots[t]->timestamp-monday<<' '<<p[t-1]<<' '<<p[t];
    }
}

// INSERT RETAIL HERE

template<class Panel>
void consume(Panel& panel, const Fields& fields) {
    if(fields[0]!=panel.product) panel.finish();
    panel.read(fields);
}

int main() {
    ios::sync_with_stdio(false);
    cin.tie(nullptr);
    panel1::Retail first;
    panel2::Retail second;
    string line;
    Fields fields{};
    bool later=false;
    while(getline(cin,line)) {
        if(!line.empty() && line.back()=='\r') line.pop_back();
        string_view rest(line);
        int width=0;
        while(true) {
            ensure(width<16);
            auto pos=rest.find('\t');
            fields[width++]=rest.substr(0,pos);
            if(pos==string_view::npos) break;
            rest.remove_prefix(pos+1);
        }
        ensure(width==14 || width==16);
        if(width==16 && !later) {
            first.finish();
            first.report();
            cout<<"NEXT\n";
            later=true;
        }
        if(later) {
            ensure(width==16);
            consume(second,fields);
        } else consume(first,fields);
    }
    ensure(cin.eof() && later);
    second.finish();
    second.report();
}

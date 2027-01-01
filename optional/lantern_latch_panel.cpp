// Replaces the scoring section of the pinned patrol_hour.cpp stream parser.
// The 25 rows include a reference at 0 and the following 24 UTC hour buckets.
struct Delay {
    I expired=0, above=0, returnedSame=0, returnedOther=0;
    I same=0, cheaper=0, dearer=0, unchanged=0;
    I feeOnly=0, feeAbove=0, peakAllowed=0;

    void observe(const Day& d, int first, I limit, int delay) {
        const int last = first + delay;
        if (last > 24) {
            ++expired;
            return;
        }
        const Row &a = d[first], &b = d[last];
        bool edited = false;
        I peak = a.total();
        for (int t=first+1; t<=last; ++t) {
            edited |= !(d[t] == a);
            peak = max(peak, d[t].total());
        }
        unchanged += !edited;
        peakAllowed += peak <= limit;
        if (a.price == b.price && a.fee != b.fee) {
            ++feeOnly;
            feeAbove += b.total() > limit;
        }
        if (b.total() > limit) ++above;
        else if (peak > limit) {
            if (a.total() == b.total()) ++returnedSame;
            else ++returnedOther;
        }
        else if (b.total() == a.total()) ++same;
        else if (b.total() < a.total()) ++cheaper;
        else ++dearer;
    }

    void write(const string& name, int delay) const {
        cout << name << ' ' << delay << ' ' << expired << ' ' << above << ' '
             << returnedSame << ' ' << returnedOther << ' ' << same << ' '
             << cheaper << ' ' << dearer << ' ' << unchanged << ' ' << feeOnly
             << ' ' << feeAbove << ' ' << peakAllowed << '\n';
    }
};

struct Panel {
    I anchors=0, missing=0, invalid=0, changed=0, complete=0, hits=0, shipping=0;
    array<Delay,5> byDelay{};

    void score(const Day& d,const string&,int present) {
        ++anchors;
        if (present < 25) { ++missing; return; }
        for (const Row& r:d) if (!r.usable()) { ++invalid; return; }
        for (const Row& r:d) if (r.flags != d[0].flags) { ++changed; return; }
        ++complete;
        const I goal = d[0].total()*95/100;
        int first = 1;
        while (first <= 24 && d[first].total() > goal) ++first;
        if (first > 24) return;
        ++hits;
        shipping += d[first].price == d[first-1].price;
        for (int delay:{1,2,4}) byDelay[delay].observe(d,first,goal,delay);
    }

    void finishItem() {}

    void write(const string& name) const {
        cout << name << " counts " << anchors << ' ' << missing << ' ' << invalid
             << ' ' << changed << ' ' << complete << ' ' << hits << ' ' << shipping << '\n';
        for (int delay:{1,2,4}) byDelay[delay].write(name,delay);
    }
};

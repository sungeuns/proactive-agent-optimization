// Offline, serialized TCP replay. Only binds loopback. The seller never sees W labels.
#include <algorithm>
#include <array>
#include <cerrno>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <iostream>
#include <stdexcept>
#include <string>
#include <vector>
#include <arpa/inet.h>
#include <netinet/tcp.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>

using U = uint32_t;
using N = uint64_t;
using Ids = std::vector<U>;
constexpr U PAGE=100, GROUP=16, SLOTS=3601, HEADER=4;
enum Kind : U { READ=1, PRICE, ADD, REMOVE, ACK, NOTIFY, AFTER, CHANGES };
void require(bool ok) { if (!ok) throw std::runtime_error("invalid workload or frame"); }
void system_ok(int n) { if (n<0) throw std::runtime_error(std::strerror(errno)); }
N ns(clockid_t id) {
  timespec ts{};
  system_ok(clock_gettime(id,&ts));
  return N(ts.tv_sec)*1000000000+ts.tv_nsec;
}
N cpu(){return ns(CLOCK_THREAD_CPUTIME_ID);}
struct Charge {
  N &total; N start;
  explicit Charge(N &counter):total(counter),start(cpu()){}
  ~Charge(){total+=cpu()-start;}
};
struct Bytes {
  std::array<U, GROUP*(HEADER+PAGE*2)> buf;
  U size=0,pos=0,frames=0;
  void reset(){size=pos=frames=0;}
  void put(U x){require(size<buf.size());buf[size++]=htonl(x);}
  U take(){require(pos<size);return ntohl(buf[pos++]);}
  void frame(U t,Kind op,U count,U serial=0){
    require(count<=PAGE);put(t);put(op);put(count);put(serial);++frames;
  }
  U header(U t,Kind op,U serial=0){
    require(take()==t && take()==op);U n=take();
    require(n<=PAGE && take()==serial);return n;
  }
};
struct Volume {
  N bytes=0,frames=0,blocks=0;
};
struct Channel {
  int shop=-1,agent=-1;
  Volume up,down;
  Bytes tx,rx;
  Channel(){
    int fd=socket(AF_INET,SOCK_STREAM,0);system_ok(fd);
    sockaddr_in a{};a.sin_family=AF_INET;a.sin_addr.s_addr=htonl(INADDR_LOOPBACK);
    socklen_t n=sizeof(a);
    system_ok(bind(fd,reinterpret_cast<sockaddr*>(&a),n));system_ok(listen(fd,1));
    system_ok(getsockname(fd,reinterpret_cast<sockaddr*>(&a),&n));
    agent=socket(AF_INET,SOCK_STREAM,0);system_ok(agent);
    system_ok(connect(agent,reinterpret_cast<sockaddr*>(&a),n));
    shop=accept(fd,nullptr,nullptr);system_ok(shop);close(fd);
    for(int s:{shop,agent}){
      int on=1;timeval tv{5,0};
      system_ok(setsockopt(s,IPPROTO_TCP,TCP_NODELAY,&on,sizeof(on)));
      system_ok(setsockopt(s,SOL_SOCKET,SO_SNDTIMEO,&tv,sizeof(tv)));
      system_ok(setsockopt(s,SOL_SOCKET,SO_RCVTIMEO,&tv,sizeof(tv)));
    }
  }
  ~Channel(){close(shop);close(agent);}
  void write(bool fromShop){
    Volume &v=fromShop?down:up;
    auto *p=reinterpret_cast<const char*>(tx.buf.data());
    U n=tx.size*4;require(n && tx.frames);v.frames+=tx.frames;++v.blocks;
    rx.reset();rx.size=tx.size;
    while(n){
      int r=send(fromShop?shop:agent,p,n,MSG_NOSIGNAL);
      if(r<0 && errno==EINTR)continue;
      system_ok(r);require(r>0);v.bytes+=r;p+=r;n-=r;
    }
    tx.reset();
  }
  void read(bool toShop){
    auto *p=reinterpret_cast<char*>(rx.buf.data());
    U n=rx.size*4;
    while(n){
      int r=recv(toShop?shop:agent,p,n,0);
      if(r<0 && errno==EINTR)continue;
      system_ok(r);require(r>0);p+=r;n-=r;
    }
  }
};
struct Row{U t,id,x,y;char k;};
struct Drop{U t,id;};
struct Expect{U id,price,shortSpan,longSpan,wait;};
struct Watch {
  Ids active,index;
  explicit Watch(U n):index(n,0){}
  void add(U i){
    require(!index[i]);active.push_back(i);index[i]=active.size();
  }
  void remove(U i){
    require(index[i]>0);U back=active.back();
    active[index[i]-1]=back;index[back]=index[i];index[i]=0;active.pop_back();
  }
};
struct Replay {
  Channel net;
  std::string name;
  bool selected,push,pull;
  U period,cursor=0;
  Watch broker;
  Ids price,subscribed,received,amount;
  std::array<Ids,SLOTS> due;
  std::array<std::vector<Expect>,SLOTS> expected;
  std::vector<Drop> log;
  N server=0,updates=0,requested=0,observed=0,wrong=0,missing=0,shortHits=0,longHits=0;
  N notices=0,rechecks=0,activated=0,retired=0,expired=0;
  explicit Replay(std::string mode,U n):
    name(mode),selected(mode=="shared"),push(selected||mode=="public"),
    pull(mode=="cursor1"||mode=="cursor5"),
    period(mode=="hour"?3600:(mode=="cursor1"?60:300)),
    broker(n),price(n),subscribed(n),received(n),amount(n){
      require(push||pull||mode=="poll5"||mode=="hour");
    }

  void roundtrip(U t,const Ids &ids,Kind op){
    auto &tx=net.tx;auto &rx=net.rx;
    bool inquiry=op==READ;
    if(inquiry)requested+=ids.size();
    for(U first=0;first<ids.size();first+=GROUP*PAGE){
      U last=std::min<U>(first+GROUP*PAGE,ids.size());
      for(U a=first;a<last;a+=PAGE){
        U m=std::min<U>(PAGE,last-a);
        tx.frame(t,op,m);
        for(U j=a;j<a+m;j++)tx.put(ids[j]);
      }
      net.write(false);
      {
        Charge work(server);net.read(true);
        while(rx.pos<rx.size){
          U m=rx.header(t,op);tx.frame(t,inquiry?PRICE:ACK,inquiry?m:0);
          for(U j=0;j<m;j++){
            U i=rx.take();require(i>0 && i<price.size());
            if(inquiry){tx.put(i);tx.put(price[i]);}
            else if(op==ADD){require(!subscribed[i]);subscribed[i]=1;++activated;}
            else {require(op==REMOVE && subscribed[i]);subscribed[i]=0;++retired;}
          }
        }
        net.write(true);
      }
      net.read(false);
      for(U a=first;a<last;a+=PAGE){
        U m=rx.header(t,inquiry?PRICE:ACK);
        require(m==(inquiry?std::min<U>(PAGE,last-a):0));
        for(U j=a;j<a+m;j++){
          U i=rx.take();require(i==ids[j]);received[i]=t+1;amount[i]=rx.take();
        }
      }
      require(rx.pos==rx.size);
    }
  }

  void notify(U t,const Ids &drops){
    auto &tx=net.tx;auto &rx=net.rx;
    for(U start=0;start<drops.size();start+=PAGE){
      U n=std::min<U>(drops.size()-start,PAGE);
      {
        Charge work(server);tx.frame(t,NOTIFY,n);
        for(U j=0;j<n;++j)tx.put(drops[start+j]);
        net.write(true);
      }
      net.read(false);
      U m=rx.header(t,NOTIFY);
      for(U j=0;j<m;j++){
        U id=rx.take();require(id<broker.index.size());++notices;
        if(broker.index[id])due[(t+60)%SLOTS].push_back(id);
      }
      require(rx.pos==rx.size);
    }
  }
  void fetch(U t,Ids &out){
    auto &tx=net.tx;auto &rx=net.rx;
    U n;
    do{
      tx.frame(t,AFTER,0,cursor);net.write(false);
      {
        Charge work(server);net.read(true);
        require(rx.take()==t && rx.take()==AFTER && rx.take()==0);
        U index=rx.take();require(index<=log.size() && rx.pos==rx.size);
        U len=std::min<U>(PAGE,log.size()-index);
        tx.frame(t,CHANGES,len,index+len);
        for(U j=0;j<len;j++){auto r=log[index+j];tx.put(r.t);tx.put(r.id);}
        net.write(true);
      }
      net.read(false);
      require(rx.take()==t && rx.take()==CHANGES);
      n=rx.take();require(n<=PAGE && rx.take()==cursor+n);cursor+=n;
      for(U j=0;j<n;j++){
        require(rx.take()<=t);U id=rx.take();++notices;
        require(id<broker.index.size());
        if(broker.index[id])out.push_back(id);
      }
      require(rx.pos==rx.size);
    }while(n==PAGE);
  }

  void play(const std::vector<Row>& rows,U finish){
    N begin=ns(CLOCK_MONOTONIC),start=cpu();
    size_t k=0;Ids add,remove,drops;
    for(U t=0;t<=finish;t++){
      add.clear();remove.clear();drops.clear();
      while(k<rows.size() && rows[k].t==t && rows[k].k=='-'){
        U id=rows[k++].id;broker.remove(id);remove.push_back(id);
      }
      while(k<rows.size() && rows[k].t==t && rows[k].k=='+'){
        U id=rows[k++].id;broker.add(id);add.push_back(id);
      }
      if(selected){
        roundtrip(t,remove,REMOVE);roundtrip(t,add,ADD);
      }
      if(k<rows.size() && rows[k].t==t && (rows[k].k=='P'||rows[k].k=='D')){
        N t0=cpu();
        while(k<rows.size() && rows[k].t==t && rows[k].k=='P'){
          auto q=rows[k++];price[q.id]=q.x;
        }
        while(k<rows.size() && rows[k].t==t && rows[k].k=='D'){
          auto q=rows[k++];require(q.x>0 && price[q.id]==q.x);
          if(push && (!selected||subscribed[q.id]))drops.push_back(q.id);
          if(pull)log.push_back({t,q.id});
        }
        updates+=cpu()-t0;
      }
      if(!drops.empty())notify(t,drops);
      while(k<rows.size() && rows[k].t==t && rows[k].k=='W'){
        auto q=rows[k++];++observed;require(q.x>0 && q.y>=q.x && price[q.id]);
        U wait=push?60:(period-t%period)%period;
        if(t+wait>=finish){++expired;continue;}
        expected[(t+wait)%SLOTS].push_back({q.id,price[q.id],q.x,q.y,wait});
      }
      require(k==rows.size()||rows[k].t>t);
      if(t==finish)break;
      if(!push && !pull){
        if(t%period==0)roundtrip(t,broker.active,READ);
      }else{
        auto &batch=due[t%SLOTS];
        if(pull && t%period==0)fetch(t,batch);
        if(!batch.empty()){
          std::sort(batch.begin(),batch.end());
          batch.erase(std::unique(batch.begin(),batch.end()),batch.end());
          batch.erase(std::remove_if(batch.begin(),batch.end(),[&](U v){return !broker.index[v];}),batch.end());
          rechecks+=batch.size();roundtrip(t,batch,READ);batch.clear();
        }
      }
      auto &labels=expected[t%SLOTS];
      for(auto a:labels){
        if(received[a.id]!=t+1){++missing;continue;}
        if(amount[a.id]!=a.price){++wrong;continue;}
        shortHits+=a.wait<a.shortSpan;
        longHits+=a.wait<a.longSpan;
      }
      labels.clear();
    }
    N elapsed=cpu()-start,wall=ns(CLOCK_MONOTONIC)-begin;
    require(k==rows.size() && broker.active.empty() && elapsed>=server+updates);
    auto u=net.up,d=net.down;
    std::cout<<name<<" "<<u.bytes<<" "<<d.bytes<<" "<<u.frames<<" "<<d.frames<<" "<<u.blocks<<" "<<d.blocks
        <<" "<<requested<<" "<<notices<<" "<<rechecks<<" "<<activated<<" "<<retired<<" "<<observed
        <<" "<<shortHits<<" "<<longHits<<" "<<missing<<" "<<wrong<<" "<<expired<<" "<<server
        <<" "<<updates<<" "<<elapsed<<" "<<wall<<std::endl;
  }
};

int main(int argc,char**argv){
  try{
    require(argc>=4);U finish=std::stoul(argv[2]);require(finish && finish<=20000000);
    std::ifstream file(argv[1]);require(file.good());
    std::vector<Row> rows;
    Row q{};U maximum=1;
    while(file>>q.t>>q.k>>q.id>>q.x>>q.y){
      require(q.id>0 && q.id<2000000 && q.t<=finish);
      maximum=std::max(maximum,q.id);
      rows.push_back(q);
    }
    require(file.eof() && !rows.empty());
    for(int j=3;j<argc;++j){Replay trial(argv[j],maximum+1);trial.play(rows,finish);}
    return 0;
  }catch(const std::exception &e){std::cerr<<e.what()<<"\n";return 1;}
}

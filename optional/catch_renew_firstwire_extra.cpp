// A sensitivity driver for the exact measured transport. No candidate code is copied.
#define main firstwire_console
#include "../tools/offerwatch_renew_firstwire.cpp"
#undef main

static int rankOf(char c){
  for(int i=0;i<5;i++)if("-+PDW"[i]==c)return i;
  throw std::runtime_error("unexpected trace tag");
}
static bool before(const Row& a,const Row& b){
  return a.t!=b.t?a.t<b.t:rankOf(a.k)<rankOf(b.k);
}
int main(int argc,char**argv){
  require(argc==2);
  std::ifstream input(argv[1]);
  Row r{};
  constexpr U end=12528000;
  std::vector<Row> original;
  std::vector<uint8_t> taken(end);
  U count=0,top=0;
  Ids activity;
  while(input>>r.t>>r.k>>r.id>>r.x>>r.y){
    require(r.t<=end && r.id<=53511);
    top=std::max(top,r.id);
    original.push_back(r);
    if(r.k=='D'){require(r.t<end);++count;taken[r.t]=1;}
    if((r.k=='D'||r.k=='P') && (activity.empty()||r.t!=activity.back()))activity.push_back(r.t);
  }
  require(input.eof() && count==19902 && top==53511 && std::is_sorted(original.begin(),original.end(),before));
  for(int j=0;j<3;j++){
    N empty=0;
    for(size_t k=0;k<activity.size();k++){
      N start=cpu();
      empty+=cpu()-start;
    }
    std::cout<<"floor "<<activity.size()<<" "<<empty<<std::endl;
  }
  {Replay test("cursor1",top+1);test.name="cursor150s";test.period=150;test.play(original,end);}
  for(int sparse=0;sparse<2;sparse++){
    std::vector<Row> extra,mixed;
    U total=count*100,id=top;
    extra.reserve(2*total);
    auto add=[&](U t){
      ++id;
      extra.push_back({t,id,1,0,'P'});
      extra.push_back({t,id,1,0,'D'});
    };
    if(sparse){
      U earliest=0;
      for(U i=0;i<total;i++){
        U t=std::max<U>(earliest,N(i)*end/total);
        while(t<end && taken[t])++t;
        require(t<end);add(t);earliest=t+1;
      }
    }else{
      for(auto q:original)if(q.k=='D')for(int i=0;i<100;i++)add(q.t);
    }
    require(id==top+total);
    std::stable_sort(extra.begin(),extra.end(),before);
    mixed.reserve(original.size()+extra.size());
    std::merge(original.begin(),original.end(),extra.begin(),extra.end(),std::back_inserter(mixed),before);
    for(auto kind:{"cursor5","public","shared"}){
      Replay test(kind,id+1);test.name=(sparse?"dispersed-":"clustered-")+test.name;
      test.play(mixed,end);
    }
  }
}

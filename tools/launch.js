// Local pilot only. No I/O, DOM, or seller-supplied code.
"use strict";
const Launch = (() => {
  const limit=4*1024*1024, maximum=2000, horizon=30*86400;
  const own=(x,k)=>Object.prototype.hasOwnProperty.call(x,k);
  const object=x=>x!==null && typeof x==="object" && !Array.isArray(x);
  const check=(x,why="format")=>{if(!x) throw new Error(why)};
  const ascii=(x,re)=>typeof x==="string" && re.test(x);
  const sku=x=>ascii(x,/^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,47}$/) && x!=="0";
  const gtin=x=>ascii(x,/^(?:\d{8}|\d{12,14})$/) && !/^0+$/.test(x)
    && [...x].reverse().reduce((sum,n,i)=>sum+Number(n)*(i%2?3:1),0)%10===0;
  const root=x=>ascii(x,/^https:\/\/(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$/) && x.length<=250;
  const bounded=s=>{check(typeof s==="string" && new TextEncoder().encode(s).length<=limit,"size");return s.replace(/^\uFEFF/,"")};
  const count=rows=>{check(Array.isArray(rows)&&rows.length>=1&&rows.length<=maximum&&rows.every(object),"rows");return rows};
  // Detect repeated keys including escaped equivalents before any field is interpreted.
  function json(text){
    const s=bounded(text);
    let i=0;
    const ws=()=>{while(/[ \t\r\n]/.test(s.charAt(i)))i++};
    const take=c=>{ws();if(s[i]===c){i++;return true}return false};
    function str(){
      ws();const start=i;check(s[i++]==='"');
      while(i<s.length){
        const c=s[i++];
        if(c==='"')return JSON.parse(s.slice(start,i));
        if(c==="\\")i++;
      }
      check(false);
    }
    const literal=/(?:null|true|false|-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[Ee][+-]?\d+)?)/y;
    function read(level){
      check(level<=32);ws();
      if(take("{")){
        const o=Object.create(null);
        if(!take("}")){
          do{
            const k=str();check(!own(o,k),"duplicate");
            check(take(":"));o[k]=read(level+1);
          }while(take(","));
          check(take("}"));
        }
        return o;
      }
      if(take("[")){
        const v=[];
        if(!take("]")){
          do{check(v.length<10000,"rows");v.push(read(level+1))}while(take(","));
          check(take("]"));
        }
        return v;
      }
      if(s[i]==='"')return str();
      literal.lastIndex=i;
      const m=literal.exec(s);check(m);
      i=literal.lastIndex;
      const x=JSON.parse(m[0]);
      if(typeof x==="number"){
        check(Number.isFinite(x));
        // Never round a non-canonical numeric identity into a valid one.
        if(Number.isInteger(x)&&(!Number.isSafeInteger(x)||String(x)!==m[0]))return undefined;
      }
      return x;
    }
    const data=read(0);ws();check(i===s.length);return data;
  }
  // Refuse alternate spellings of fields that control publication.
  function spellings(keys,allowed){
    for(const k of keys){
      const flat=k.toLowerCase().replace(/[^a-z]/g,"");
      if(["disclosuredate","itemgroupid","nextpagetoken"].includes(flat))
        check(allowed.includes(k),"spelling");
    }
  }
  function table(text,delimiter){
    const s=bounded(text);const rows=[];let fields=[],value="",state=0;
    check(delimiter===","||delimiter==="\t");
    for(let i=0;i<=s.length;i++){
      const c=s[i];
      if(state===1){
        check(c!==undefined);
        if(c==='"'){
          if(s[i+1]==='"'){value+='"';i++}else state=2;
        }else value+=c;
      }else if(c===delimiter||c==="\r"||c==="\n"||c===undefined){
        if(c===undefined&&!fields.length&&!value&&state===0)break;
        check(fields.length<256);
        fields.push(value);value="";state=0;
        if(c!==delimiter){
          if(c==="\r"){check(s[i+1]==="\n");i++}
          rows.push(fields);fields=[];check(rows.length<=maximum+1,"rows");
        }
      }else if(c==='"'){check(state===0&&!value);state=1}
      else{check(state!==2);value+=c}
    }
    const header=rows.shift();
    check(header&&new Set(header).size===header.length&&header.every(k=>k&&k.trim()===k),"duplicate");
    check(header.includes("id")&&header.includes("sale_price_effective_date"),"header");
    spellings(header,["disclosure_date","item_group_id"]);
    return rows.map(fields=>{
      check(fields.length===header.length,"columns");
      const r=Object.fromEntries(header.map((k,i)=>[k,fields[i]]));
      const span=r.sale_price_effective_date.split("/");
      const attrs={link:r.link,price:r.price,salePrice:r.sale_price,availability:r.availability,
        salePriceEffectiveDate:span.length===2?{startTime:span[0],endTime:span[1]}:null};
      if(r.disclosure_date)attrs.disclosureDate=r.disclosure_date;
      if(r.gtin)attrs.gtins=[r.gtin];
      if(r.item_group_id)attrs.itemGroupId=r.item_group_id;
      return {offerId:r.id,feedLabel:r.feed_label,contentLanguage:r.content_language,productAttributes:attrs};
    });
  }
  function merchant(s,kind){
    if(kind==="csv"||kind==="tsv")return count(table(s,kind==="csv"?",":"\t"));
    check(kind==="json");
    const data=json(s);
    check(object(data)&&!own(data,"nextPageToken")&&!own(data,"next_page_token"),"partial");
    const records=count(own(data,"products")?data.products:[data]);
    spellings(Object.keys(data),[]);
    for(const r of records){
      spellings(Object.keys(r),[]);
      if(object(r.productAttributes))spellings(Object.keys(r.productAttributes),["disclosureDate","itemGroupId","item_group_id"]);
    }
    return records;
  }
  function time(value){
    check(typeof value==="string","time");
    const m=/^(20\d\d-\d\d-\d\d)T(\d\d:\d\d)(:\d\d)?(?:\.0{1,9})?(Z|[+-]\d\d:?\d\d)$/.exec(value);
    check(m && (m[3]||!value.includes(".")),"time");
    const local=m[1]+"T"+m[2]+(m[3]||":00"), z=m[4].replace(":","");
    const stamp=Date.parse(local+"Z");
    check(Number.isFinite(stamp)&&new Date(stamp).toISOString().slice(0,19)===local,"time");
    if(z==="Z")return stamp/1000;
    const minutes=Number(z.slice(3)), delta=Number(z.slice(1,3))*60+minutes;
    check(z!=="-0000"&&minutes<60&&delta<=840,"time");
    return stamp/1000-(z[0]==="+"?1:-1)*delta*60;
  }
  const gmt=v=>{check(ascii(v,/^20\d\d-\d\d-\d\dT\d\d:\d\d:\d\d$/),"saved");return time(v+"Z")};
  const once=(rows,get)=>{
    const map=new Map();
    for(const row of rows){const k=get(row);map.set(k,map.has(k)?null:row)}
    return map;
  };
  function money(value,table){
    if(table){
      check(ascii(value,/^[1-9]\d{0,11}(?:\.0{1,2})? KRW$/),"price");
      return String(parseInt(value,10));
    }
    check(object(value)&&value.currencyCode==="KRW"&&ascii(value.amountMicros,/^[1-9]\d{0,11}000000$/),"price");
    return value.amountMicros.slice(0,-6);
  }
  function audit({source,kind="json",saved=null,origin,language,label,now}){
    check(Number.isSafeInteger(now)&&now>=946684800&&now<4102444800,"time");
    const feed=merchant(source,kind), ids=once(feed,x=>x.offerId), urls=once(feed,x=>x.productAttributes?.link);
    const shop=saved===null?null:count(json(saved));
    const approved=[],reasons=[],clock=[];
    let byId,bySku,byLink;
    if(shop){
      check(root(origin)&&ascii(label,/^[A-Z0-9_-]{1,20}$/)&&ascii(language,/^[a-z]{2,3}$/),"scope");
      byId=once(shop,x=>x.id);
      bySku=once(shop,x=>typeof x.sku==="string"?x.sku.toLowerCase():null);
      byLink=once(shop,x=>x.permalink);
    }
    for(const [i,row] of feed.entries()){
      const number=i+1;
      try{
        const key=row.offerId,x=row.productAttributes;
        check(ascii(key,/^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,49}$/)&&ids.get(key)===row,"id");
        check(object(x)&&object(x.salePriceEffectiveDate),"missing");
        const start=time(x.salePriceEffectiveDate.startTime),end=time(x.salePriceEffectiveDate.endTime);
        check(start<end,"order");
        check(start>now&&start<=now+horizon,"range");
        check(!own(x,"disclosureDate")||time(x.disclosureDate)<=now,"embargo");
        clock.push(number);
        if(!shop)continue;
        check(row.feedLabel===label&&row.contentLanguage===language,"market");
        check(/^gla_[1-9]\d{0,11}$/.test(key),"mapping");
        const id=Number(key.slice(4)),p=byId.get(id);
        check(p&&p.id===id,"mapping");
        check(sku(p.sku)&&bySku.get(p.sku.toLowerCase())===p,"sku");
        check(!own(x,"itemGroupId")&&!own(x,"item_group_id")&&!p.password&&!p.password_protected&&!p.is_password_protected,"stock");
        check(p.type==="simple"&&p.status==="publish"&&p.parent_id===0&&p.catalog_visibility==="visible"&&p.stock_status==="instock"&&
          (kind==="json"?x.availability==="IN_STOCK":x.availability==="in_stock"||x.availability==="in stock"),"stock");
        const link=x.link;
        check(typeof link==="string"&&link.startsWith(origin+"/")&&link===p.permalink&&urls.get(link)===row&&byLink.get(link)===p&&
          !/[\\\s#\x00-\x1f\x7f]/.test(link)&&new URL(link).href===link,"link");
        if(own(x,"gtins")||p.global_unique_id){
          check(Array.isArray(x.gtins)&&x.gtins.length===1&&gtin(p.global_unique_id)&&x.gtins[0]===p.global_unique_id,"gtin");
        }
        check(start===gmt(p.date_on_sale_from_gmt)&&end===gmt(p.date_on_sale_to_gmt),"saved");
        const unit=money(x.salePrice,kind!=="json"),reg=money(x.price,kind!=="json");
        check(p.sale_price===unit&&p.regular_price===reg&&Number(unit)<Number(reg),"price");
        approved.push({number,id,sku:p.sku,start});
      }catch(e){reasons.push({number,code:e instanceof TypeError?"format":e.message})}
    }
    return {rows:feed.length,clock,approved,reasons,origin,now};
  }
  const utc=n=>new Date(n*1000).toISOString().slice(0,19)+"Z";
  function exportRows(report,allow){
    check(allow===true&&report.approved.length&&root(report.origin),"approval");
    const {origin,now}=report;
    const rows=[...report.approved].sort((x,y)=>x.start-y.start||x.id-y.id);
    const checks=[];let html="<!doctype html><html lang=\"ko\"><meta charset=\"utf-8\"><title>상품 확인 일정</title>\n";
    html+="<p>"+origin+" · 작성 "+utc(now)+"</p>\n";
    for(const r of rows){
      check(sku(r.sku)&&Number.isSafeInteger(r.id)&&r.id>0&&r.start>now&&r.start<=now+horizon);
      if(checks.at(-1)?.[0]!==r.start)checks.push([r.start,[]]);
      checks.at(-1)[1].push([r.id,r.sku]);
      html+="<p>"+r.id+" · "+r.sku+" · 다음 확인 "+utc(r.start)+"</p>\n";
    }
    return {json:JSON.stringify({format:"offerwatch-starts-1",origin,created:now,checks})+"\n",html:html+"</html>\n"};
  }
  return Object.freeze({audit,exportRows,merchant,time,utc,limit,maximum});
})();
if(typeof module!=="undefined")module.exports=Launch;

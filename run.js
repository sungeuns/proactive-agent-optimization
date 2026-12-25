"use strict";
const fs=require('node:fs'),path=require('node:path');
const {grade,simulate,sample}=require('./docs/engine.js');
const write=(name,obj)=>fs.writeFileSync(path.join(__dirname,name),JSON.stringify(obj,null,2)+'\n');
if (process.argv[2]) {
  const rows=JSON.parse(fs.readFileSync(process.argv[2],'utf8'));
  console.log(JSON.stringify(grade(rows),null,2));
} else {
  const results = [
    simulate(360,45),simulate(60,45),simulate(15,45),
    simulate(360,45,0),simulate(360,45,1),simulate(360,45,1,60),
    simulate(360,1440),simulate(360,45,10,2,45)
  ];
  console.table(results);
  write("results/timing.json",results);
  write("pilot/example.json",sample);
  write("results/example-report.json",grade(sample));
}

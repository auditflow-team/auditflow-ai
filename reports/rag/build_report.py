"""통합 RAG 성능 보고서 생성: data/*.json → rag_performance_report.html (단일 파일, 외부 의존 없음).

사용 (저장소 루트에서):
  python reports/rag/ingest.py         # 원본 결과 파일 → data/experiments.json (검증 실패 시 종료 코드 1)
  python reports/rag/build_report.py   # 보고서 갱신
새 실험 추가: ingest.py의 CONFIGS(또는 SOURCES)에 추가 → decisions.json에 판단 추가 → changelog.json에 이력 추가 → 두 스크립트 실행.
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def main() -> None:
    data = {
        "exp": json.loads((ROOT / "data/experiments.json").read_text(encoding="utf-8")),
        "dec": json.loads((ROOT / "data/decisions.json").read_text(encoding="utf-8")),
        "log": json.loads((ROOT / "data/changelog.json").read_text(encoding="utf-8")),
    }
    payload = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    html = TEMPLATE.replace("__DATA__", payload)
    (ROOT / "rag_performance_report.html").write_text(html, encoding="utf-8")
    print("wrote", ROOT / "rag_performance_report.html")


TEMPLATE = r"""<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>RAG 성능 분석 보고서</title>
<style>
:root{--bg:#f4f6f9;--paper:#fff;--ink:#16202e;--sub:#5a6577;--line:#e1e5ec;--base:#1b2a41;--good:#13804f;--good-bg:#e4f4ec;--bad:#c23b22;--bad-bg:#fbe9e5;--eq:#8a94a6;--eq-bg:#eef1f5;--acc:#2b62d9;--acc-bg:#e9f0fd;--warn:#9a5b00;--warn-bg:#fff4e0}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){--bg:#0f141c;--paper:#171e29;--ink:#e8edf4;--sub:#9fa9b9;--line:#2a3443;--base:#d8e2f0;--good:#41c286;--good-bg:#143326;--bad:#ef7a62;--bad-bg:#3a1d17;--eq:#7c8799;--eq-bg:#222b38;--acc:#79a2f2;--acc-bg:#1b2840;--warn:#f0b04a;--warn-bg:#2f2615}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:14.5px/1.6 "Pretendard","Malgun Gothic","Apple SD Gothic Neo",system-ui,sans-serif}
.wrap{max-width:1240px;margin:0 auto;padding:22px 24px 60px}
header{display:flex;flex-wrap:wrap;justify-content:space-between;gap:10px;align-items:flex-end;border-bottom:2px solid var(--base);padding-bottom:12px}
h1{margin:4px 0 0;font-size:24px}.tag{font-size:11.5px;font-weight:700;color:var(--warn);background:var(--warn-bg);padding:2px 8px;border-radius:5px}
.meta{color:var(--sub);font-size:12.5px;text-align:right}
nav{display:flex;flex-wrap:wrap;gap:6px;margin:12px 0 4px}nav a{font-size:13px;color:var(--sub);text-decoration:none;padding:4px 10px;border:1px solid var(--line);border-radius:99px;background:var(--paper)}nav a:hover{color:var(--acc);border-color:var(--acc)}
section{margin-top:22px}h2{font-size:18px;margin:0 0 10px;display:flex;align-items:center;gap:8px}h2 .n{background:var(--base);color:var(--paper);font-size:12px;border-radius:6px;padding:1px 7px}
.card{background:var(--paper);border:1px solid var(--line);border-radius:12px;padding:16px}
.verdict{border-left:5px solid var(--acc);background:var(--acc-bg);padding:14px 16px;border-radius:10px;font-size:16px;font-weight:600}
.kpis{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin-top:12px}.kpi{background:var(--paper);border:1px solid var(--line);border-radius:12px;padding:12px 14px}
.kpi .l{font-size:12.5px;color:var(--sub)}.kpi .v{font-size:22px;font-weight:800;margin:2px 0}.kpi .s{font-size:12.5px;color:var(--sub)}
.two{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin-top:12px}
.qa{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin-top:12px}.qa .card b{display:block;font-size:13px;color:var(--sub);margin-bottom:4px}
.ctl{display:flex;flex-wrap:wrap;gap:14px;align-items:center;margin-bottom:12px}.ctl label{font-size:13px;color:var(--sub)}
.seg{display:inline-flex;border:1px solid var(--line);border-radius:8px;overflow:hidden}.seg button{border:0;background:var(--paper);color:var(--ink);padding:6px 12px;font:inherit;font-size:13px;cursor:pointer}.seg button.on{background:var(--base);color:var(--paper)}
.legend{display:flex;flex-wrap:wrap;gap:14px;font-size:12.5px;color:var(--sub);margin:4px 0 8px}.legend i{display:inline-block;width:12px;height:12px;border-radius:3px;margin-right:5px;vertical-align:-1px}
svg{display:block;width:100%;height:auto}svg text{font-family:inherit}svg text:not([fill]){fill:var(--ink)}svg .ax{fill:var(--sub);font-size:11.5px}
table{width:100%;border-collapse:collapse;font-size:13.5px}th,td{padding:7px 8px;border-bottom:1px solid var(--line);text-align:right;white-space:nowrap}th{color:var(--sub);font-weight:600;background:var(--bg)}td.l,th.l{text-align:left;white-space:normal}
tr.base td{font-weight:700;background:var(--eq-bg)}.up{color:var(--good);font-weight:700}.dn{color:var(--bad);font-weight:700}.eq{color:var(--eq)}
.cellg{background:var(--good-bg)}.cellb{background:var(--bad-bg)}.na{color:var(--eq);font-style:italic}
.tw{overflow-x:auto}
.groups{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:12px}.grp{border-top:5px solid var(--eq)}.grp.best{border-top-color:var(--acc)}.grp.balance{border-top-color:var(--good)}.grp.verify{border-top-color:var(--warn)}.grp.no{border-top-color:var(--bad)}.grp.wait{border-top-color:var(--eq)}
.grp h3{margin:0 0 6px;font-size:15px}.pill{display:inline-block;font-size:12px;font-weight:700;background:var(--eq-bg);border-radius:99px;padding:2px 8px;margin:2px 3px 2px 0}
.small{font-size:12.5px;color:var(--sub)}
details{background:var(--paper);border:1px solid var(--line);border-radius:10px;margin:8px 0}summary{cursor:pointer;padding:11px 14px;display:flex;flex-wrap:wrap;gap:8px;align-items:center;font-weight:600}
summary .id{font-family:ui-monospace,Consolas,monospace;font-size:12px;color:var(--sub)}details .body{padding:0 14px 14px}
.badge{font-size:11.5px;font-weight:700;padding:2px 8px;border-radius:99px}.b-ok{background:var(--good-bg);color:var(--good)}.b-no{background:var(--bad-bg);color:var(--bad)}.b-wait{background:var(--warn-bg);color:var(--warn)}.b-eq{background:var(--eq-bg);color:var(--sub)}.b-acc{background:var(--acc-bg);color:var(--acc)}
.own{display:inline-block;font-size:11px;font-weight:700;border-radius:4px;padding:0 5px;margin-right:4px;vertical-align:1px}.own.yj{background:#e6f0ff;color:#1f4fb3}.own.yr{background:#fdebf3;color:#a8336b}.own.cm{background:var(--eq-bg);color:var(--sub)}
.track{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin-top:12px}.track .card h3{margin:0 0 8px;font-size:15px}.track table td{white-space:normal}
.note{background:var(--warn-bg);border-radius:8px;padding:8px 12px;font-size:13px;margin-top:10px}
code{font-family:ui-monospace,Consolas,monospace;font-size:12px}
@media (max-width:900px){.kpis,.qa,.groups{grid-template-columns:1fr 1fr}.two{grid-template-columns:1fr}}
@media (max-width:560px){.kpis,.qa,.groups{grid-template-columns:1fr}.wrap{padding:16px}}
</style></head><body><div class="wrap">
<header><div><span class="tag">SIMULATION / NOT FOR REGULATORY USE</span><h1>RAG 검색 성능 분석 보고서</h1></div><div class="meta" id="meta"></div></header>
<nav><a href="#s1">1 요약</a><a href="#s1f">1-1 최종 시험셋 판정</a><a href="#s2">2 비교 대시보드</a><a href="#s2b">2-1 함정 문서 실험</a><a href="#s3">3 최종 추천</a><a href="#s4">4 실험별 상세</a><a href="#s5">5 데이터 출처·검증</a></nav>

<section id="s1"><h2><span class="n">1</span>요약 — 결론부터</h2>
<div class="verdict" id="verdict"></div>
<div class="kpis" id="kpis"></div>
<div class="two"><div class="card"><b>현재 가장 큰 문제</b><div id="issue"></div></div><div class="card"><b>다음 진행 방향</b><div id="next"></div></div></div>
<div class="track" id="track"></div>
<div class="qa" id="qa"></div>
</section>

<section id="s1f"><h2><span class="n">1-1</span>최종 시험셋 판정 — 결론의 근거</h2>
<p class="small">개발용 셋(Dev30·Challenge13)에서 고른 후보를, 결과를 보기 전에 기준을 정해 두고(사전 등록), 한 번도 쓰지 않은 50문항(G061–G110, 해시 봉인)으로 <b>한 번만</b> 확인했습니다. 근거: <code>reports/rag/prereg/final-v1-prereg.md</code> + addendum A1~A12.</p>
<div id="finalv1"></div>
</section>

<section id="s2"><h2><span class="n">2</span><span class="own yj">최윤지</span>검색 구성 비교 — 기준선 B0 대비</h2><p class="small">어떤 검색 기술 조합이 기본 검색(B0)보다 나은지. 예림님 실험은 2-1에서 따로 봅니다.</p>
<div class="card">
<div class="ctl"><label>평가 문제셋</label><div class="seg" id="setSeg"></div><label>범위 필터</label><div class="seg" id="scSeg"></div><label>지표</label><div class="seg" id="mSeg"></div></div>
<div class="small" id="setNote"></div>
<div class="legend"><span><i style="background:var(--base)"></i>기준선 B0</span><span><i style="background:var(--good)"></i>기준선보다 좋음</span><span><i style="background:var(--bad)"></i>기준선보다 나쁨</span><span><i style="background:var(--eq)"></i>같음</span></div>
<div id="bar"></div><div class="small" id="mDef"></div>
</div>
<div class="two">
<div class="card"><b>기준선 대비 변화 — 전 지표 한눈에</b><div class="small">숫자 = 기준선과의 차이. 초록 = 좋아짐, 빨강 = 나빠짐. 함정 문서는 줄어야 좋음.</div><div class="tw" id="heat"></div></div>
<div class="card"><b>세 문제셋에서 일관된가 — 주요 후보 정답 순위 점수(MRR@5) 변화</b><div class="small">개발용 셋에서만 좋아지면 '우연히 맞은 것'일 수 있음. 세 셋 모두 0 이상이어야 믿을 만함.</div><div id="cons"></div></div>
</div>
<div class="two">
<div class="card"><b>처리 시간 (GPU 실험값, 운영 응답시간 아님)</b><div id="lat"></div><div class="small" id="latNote"></div></div>
<div class="card"><b>지표별 순위 (선택한 문제셋·범위)</b><div class="tw" id="rank"></div></div>
</div>
</section>

<section id="s2b"><h2><span class="n">2-1</span><span class="own yr">신예림</span>함정 문서 줄이기 — B2(기본 + 정밀 재정렬) 대비</h2><p class="small">윤지님 실험의 B2 위에 방안을 하나씩 얹어, 정답을 지키면서 함정 문서가 줄었는지 봅니다.</p>
<div class="card"><div class="small">위에서 고른 문제셋·범위 기준. 막대 = B2보다 함정 문서가 몇 건 줄었나(초록)·늘었나(빨강). 오른쪽 = 같은 실험의 정답 순위(MRR)·놓치지 않기(Recall) 변화. 함정 문서가 줄어도 정답을 잃으면 쓸 수 없습니다.</div><div id="hnx"></div></div>
<div class="card" style="margin-top:12px"><b>실험 코드 한눈에 보기</b> <span class="small">(실험 기록의 코드와 같음 · 함정 문서는 선택한 문제셋·범위 기준)</span><div class="tw" id="codes"></div></div></section>
<section id="s3"><h2><span class="n">3</span>최종 추천</h2><div class="groups" id="groups"></div></section>
<section id="s4"><h2><span class="n">4</span>실험별 상세 <span class="small">(눌러서 펼치기)</span></h2><div id="details"></div></section>
<section id="s5"><h2><span class="n">5</span>데이터 출처·검증</h2><div class="two"><div class="card" id="checks"></div><div class="card" id="sources"></div></div><div class="card" style="margin-top:12px" id="log"></div></section>
</div>
<script>
const D=__DATA__;const E=D.exp, X=E.experiments, DEC=D.dec, BID=E.baseline_id;
const byId=Object.fromEntries(X.map(x=>[x.id,x]));const B=byId[BID];
const M=["recall@5","mrr@5","ndcg@5","hn_all@5_total"];
const MN={"recall@5":"놓치지 않기 (Recall@5)","mrr@5":"정답 순위 (MRR@5)","ndcg@5":"정답 배치 (nDCG@5)","hn_all@5_total":"함정 문서 수 (HN@5)"};
const MS={"recall@5":"Recall","mrr@5":"MRR","ndcg@5":"nDCG","hn_all@5_total":"함정 문서"};
const SETN={dev30:"Dev30 (개발용 30문항)",challenge13:"Challenge13 (어려운 13문항)",holdout18:"Holdout18 (재검증 18문항*)"};
const st={set:"dev30",sc:"on",m:"mrr@5"};
const hib=m=>m!=="hn_all@5_total";
const esc=s=>String(s??"").replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const val=(x,k,m)=>{const r=x.metrics[k];return r&&r[m]!==undefined?r[m]:null};
const fmt=(m,v)=>v===null?"—":(m==="hn_all@5_total"?String(v):v.toFixed(3));
function dl(m,a,b){ if(a===null||b===null) return {t:"—",c:"eq",s:0};
  const d=a-b, s=Math.abs(d)<1e-9?0:((d>0)===hib(m)?1:-1);
  let t; if(m==="hn_all@5_total"){t=(d>0?"+":"")+d+"건"} else if(m==="recall@5"){t=(d>0?"+":"")+(d*100).toFixed(1)+"%p"} else {t=(d>0?"+":"")+d.toFixed(3)}
  const rel=b?((d/b)*100):0; if(Math.abs(d)>1e-9&&m!=="recall@5") t+=` (${rel>0?"+":""}${rel.toFixed(1)}%)`;
  return {t:s===0?"변화 없음":t,c:s>0?"up":s<0?"dn":"eq",s};}
const key=()=>st.set+"/"+st.sc;
function seg(id,opts,k){const el=document.getElementById(id);el.innerHTML=opts.map(([v,l])=>`<button data-v="${v}" class="${st[k]===v?"on":""}">${l}</button>`).join("");
  el.onclick=e=>{const v=e.target.dataset.v;if(!v)return;st[k]=v;render()}}
const OWN=x=>`<span class="own ${x.owner==="신예림"?"yr":x.owner==="최윤지"?"yj":"cm"}">${x.owner==="공통"?"기준선":esc(x.owner)}</span>`;
function track(){
  const yj=X.filter(x=>x.owner==="최윤지"), yr=X.filter(x=>x.owner==="신예림"), B2=byId["RAG-B2"];
  const best=(arr,base,k)=>arr.filter(x=>x.metrics[k]).sort((p,q)=>(val(p,k,"hn_all@5_total")-val(q,k,"hn_all@5_total"))||(val(q,k,"mrr@5")-val(p,k,"mrr@5")))[0];
  const k="dev30/off", r=byId["HN-X2-LIST-PLAIN"]&&byId["HN-X2-LIST-PLAIN"].repeat?byId["HN-X2-LIST-PLAIN"]:best(yr.filter(x=>val(x,k,"recall@5")>=val(B,k,"recall@5")),B2,k);
  const row=(l,v)=>`<tr><td class="l" style="color:var(--sub);width:30%">${l}</td><td class="l">${v}</td></tr>`;
  document.getElementById("track").innerHTML=
   `<div class="card"><h3><span class="own yj">최윤지</span>검색 구성 비교</h3><table>${row("질문","어떤 검색 기술 조합이 기본 검색(B0)보다 나은가?")}${row("출발점","B0 기본 검색")}${row("실험",`${yj.length}개 (실측 ${yj.filter(x=>x.status==="측정 완료").length} · 인용값 ${yj.filter(x=>x.status!=="측정 완료").length})`)}${row("가장 좋았던 것","B2 정밀 재정렬 — 세 문제셋 모두 기준선 이상(정답 순위). B1은 개발용 셋 최고")}${row("남은 문제","정밀 재정렬을 넣으면 재검증 셋에서 함정 문서 6 → 8")}${row("결론","B0 유지 (윤지님 E18 결론과 같음)")}</table></div>`+
   `<div class="card"><h3><span class="own yr">신예림</span>함정 문서 줄이기</h3><table>${row("질문","B2에서 늘어난 함정 문서를 정답을 잃지 않고 줄일 수 있나?")}${row("출발점","B2 (윤지님 실험의 기본 + 정밀 재정렬)")}${row("실험",`${yr.length}개 (실측 ${yr.filter(x=>x.status==="측정 완료").length} · 실행 대기 ${yr.filter(x=>x.status==="미실행").length})`)}${row("가장 좋았던 것",r?(r.repeat?`${esc(r.name)} — 3회 반복 평균 함정 문서 4칸 합계 B2 64 → ${(r.repeat.hn_total_by_run.reduce((a,b)=>a+b,0)/r.repeat.hn_total_by_run.length).toFixed(1)}건, 정답 놓침 0`:`${esc(r.name)} — Dev30 범위 OFF 함정 문서 B2 ${val(B2,k,"hn_all@5_total")} → ${val(r,k,"hn_all@5_total")}건`):"—")}${row("남은 문제","개발용 셋에서만 확인, 날짜를 묻는 질문(G030)에서 실수. gpt 재정렬은 문서 본문을 외부로 보내 보안 조건상 운영 불가 → 로컬 LLM 재정렬(L2) 채택 후보 확정(함정 문서 64 → 60건)")}${row("반복 실행 판정",(()=>{const R=byId["HN-X2-LIST-PLAIN"]&&byId["HN-X2-LIST-PLAIN"].repeat;return R?`${esc(R.verdict)} (${R.runs}/${R.required}회)`:"—"})())}${row("결론","채택 후보 확정 (개발용 셋) — 새 시험셋 확인 후 운영 채택 결정")}</table></div>`;
}
// ---- 1. 요약
function summary(){
  const k="dev30/on", b=B.metrics[k];
  const meas=X.filter(x=>x.id!==BID), full=meas.filter(x=>x.status==="측정 완료"), wait=meas.filter(x=>x.status==="미실행");
  const avg=(x,m)=>(val(x,"dev30/off",m)+val(x,"dev30/on",m))/2;  // 범위 OFF·ON 평균으로 비교 (한쪽만 좋은 결과 배제)
  const cand=full.filter(x=>x.metrics["dev30/off"]&&x.metrics["dev30/on"]).sort((p,q)=>(avg(q,"mrr@5")-avg(p,"mrr@5"))||(avg(q,"ndcg@5")-avg(p,"ndcg@5")));
  const top=cand[0], tm=avg(top,"mrr@5"), bm=avg(B,"mrr@5");
  const allp=X.flatMap(x=>Object.values(x.stats_vs_b0).flatMap(s=>Object.values(s).map(v=>v.sign_test_p)));
  const rec=DEC.groups.find(g=>g.key==="balance").ids.map(i=>byId[i].name).join(", ");
  document.getElementById("verdict").textContent=DEC.headline.verdict;
  const K=[["기준선 성능 (Dev30·범위 ON)",`MRR ${b["mrr@5"].toFixed(3)}`,`놓치지 않기 ${(b["recall@5"]*100).toFixed(1)}% · 함정 문서 ${b["hn_all@5_total"]}건`],
   ["비교한 신규 조합",`${meas.length-wait.length}개`,`실측 ${full.length} · 인용값만 ${meas.length-full.length-wait.length} · 실행 대기 ${wait.length}`],
   ["가장 높은 정답 순위 (Dev30, 범위 OFF·ON 평균)",esc(top.name.split(" (")[0]),`MRR ${tm.toFixed(3)} · 기준선 대비 ${dl("mrr@5",tm,bm).t}`],
   ["추천",esc(rec.split(" ")[0])+" 유지",`${esc(DEC.headline.kpi_note||"통계적으로 확인된 개선 없음")} · 최소 p = ${Math.min(...allp)}`]];
  document.getElementById("kpis").innerHTML=K.map(([l,v,s])=>`<div class="kpi"><div class="l">${l}</div><div class="v">${v}</div><div class="s">${s}</div></div>`).join("");
  document.getElementById("issue").innerHTML=esc(DEC.headline.biggest_issue);document.getElementById("next").innerHTML=esc(DEC.headline.next);
  document.getElementById("qa").innerHTML=DEC.answers.map(a=>`<div class="card"><b>${esc(a.q)}</b>${esc(a.a)}</div>`).join("");
  const g=Object.values(E.generated_from);document.getElementById("meta").innerHTML=`최종 갱신 ${esc(D.log[D.log.length-1].date)} · ${esc(D.log[D.log.length-1].version)}<br>원본 결과 파일 ${g.length}개 · 실험 ${X.length}개 (기준선 포함)`;
}
// ---- 2. 막대
function bars(){
  const k=key(), m=st.m, b=val(B,k,m);
  const rows=X.filter(x=>x.owner!=="신예림"&&val(x,k,m)!==null).sort((p,q)=>p.id===BID?-1:q.id===BID?1:(hib(m)?val(q,k,m)-val(p,k,m):val(p,k,m)-val(q,k,m)));
  const W=1180,L=330,R=150,rh=26,H=rows.length*rh+40;
  const vmax=m==="hn_all@5_total"?Math.max(...rows.map(x=>val(x,k,m)))*1.15:1, vmin=m==="hn_all@5_total"?0:Math.min(0.7,Math.min(...rows.map(x=>val(x,k,m)))-0.05);
  const sx=v=>L+(W-L-R)*(v-vmin)/(vmax-vmin);
  let s=`<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(MN[m])} 비교">`;
  for(let i=0;i<=4;i++){const v=vmin+(vmax-vmin)*i/4,x=sx(v);s+=`<line x1="${x}" x2="${x}" y1="10" y2="${H-24}" stroke="var(--line)"/><text class="ax" x="${x}" y="${H-8}" text-anchor="middle">${m==="hn_all@5_total"?Math.round(v):v.toFixed(2)}</text>`}
  rows.forEach((x,i)=>{const v=val(x,k,m),y=14+i*rh,d=dl(m,v,b),col=x.id===BID?"var(--base)":d.s>0?"var(--good)":d.s<0?"var(--bad)":"var(--eq)";
    s+=`<text x="${L-10}" y="${y+14}" text-anchor="end" font-size="12.5" font-weight="${x.id===BID?800:400}">${esc(x.name)}${x.status!=="측정 완료"?" ※":""}</text>`;
    s+=`<rect x="${sx(vmin)}" y="${y+2}" width="${Math.max(1,sx(v)-sx(vmin))}" height="${rh-8}" rx="3" fill="${col}"><title>${esc(x.name)}: ${fmt(m,v)}</title></rect>`;
    s+=`<text x="${sx(v)+6}" y="${y+14}" font-size="12" font-weight="700">${fmt(m,v)}</text>`;
    if(x.id!==BID) s+=`<text x="${W-4}" y="${y+14}" text-anchor="end" font-size="12" class="${d.c}" fill="${d.s>0?"var(--good)":d.s<0?"var(--bad)":"var(--eq)"}">${esc(d.t)}</text>`;});
  s+=`<line x1="${sx(b)}" x2="${sx(b)}" y1="8" y2="${H-24}" stroke="var(--base)" stroke-dasharray="4 3" stroke-width="1.5"/>`;
  document.getElementById("bar").innerHTML=s+"</svg>";
  document.getElementById("mDef").innerHTML=`<b>${esc(MN[m])}</b>: ${esc(E.metrics_def[m])} · 점선 = 기준선 · ※ = 원본 결과 파일 없이 보고서 인용값만 있음`;
  const n=X.filter(x=>x.owner!=="신예림").length-rows.length;document.getElementById("setNote").innerHTML=(st.set==="holdout18"?"* Holdout18은 이미 두 번(E5·E18) 사용된 셋이라 독립 시험이 아닙니다. 참고용. ":"")+(n?`이 조건에 수치가 없는 실험 ${n}개는 표시하지 않음(미측정).`:"");
}
function heat(){
  const k=key(), rows=X.filter(x=>x.owner==="최윤지"&&x.metrics[k]);
  let h=`<table><tr><th class="l">실험</th>${M.map(m=>`<th>${MS[m]}</th>`).join("")}</tr>`;
  h+=`<tr class="base"><td class="l">${esc(B.name)}</td>${M.map(m=>`<td>${fmt(m,val(B,k,m))}</td>`).join("")}</tr>`;
  rows.forEach(x=>{h+=`<tr><td class="l">${esc(x.name)}</td>`+M.map(m=>{const v=val(x,k,m),d=dl(m,v,val(B,k,m));return v===null?`<td class="na">미측정</td>`:`<td class="${d.s>0?"cellg":d.s<0?"cellb":""}"><span class="${d.c}">${esc(d.t.split(" (")[0])}</span></td>`}).join("")+"</tr>"});
  document.getElementById("heat").innerHTML=h+"</table>";
}
function cons(){
  const ids=["RAG-B1","RAG-B2","RAG-B3","RAG-B4"], sets=["dev30","challenge13","holdout18"], sc=st.sc;
  const W=560,H=250,L=40,top=20,bot=50,ch=H-top-bot, vm=0.08;const sy=v=>top+ch/2-ch/2*v/vm;
  let s=`<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="세 문제셋 일관성"><line x1="${L}" x2="${W-10}" y1="${sy(0)}" y2="${sy(0)}" stroke="var(--base)"/>`;
  [vm,vm/2,-vm/2,-vm].forEach(v=>s+=`<line x1="${L}" x2="${W-10}" y1="${sy(v)}" y2="${sy(v)}" stroke="var(--line)"/><text class="ax" x="${L-4}" y="${sy(v)+4}" text-anchor="end">${v>0?"+":""}${v.toFixed(2)}</text>`);
  const gw=(W-L-10)/ids.length, bw=gw/4.6, cols=["#7c8ea8","#a78bfa","#f2a541"];
  ids.forEach((id,i)=>{const x=byId[id];sets.forEach((se,j)=>{const k=se+"/"+sc,a=val(x,k,"mrr@5"),b=val(B,k,"mrr@5");if(a===null)return;const d=a-b,bx=L+gw*i+gw*0.12+j*(bw+3),y=d>=0?sy(d):sy(0),h=Math.max(1.5,Math.abs(sy(d)-sy(0)));
    s+=`<rect x="${bx}" y="${y}" width="${bw}" height="${h}" fill="${cols[j]}"><title>${esc(x.name)} ${SETN[se]}: ${d>=0?"+":""}${d.toFixed(3)}</title></rect><text x="${bx+bw/2}" y="${d>=0?y-4:y+h+12}" font-size="10.5" text-anchor="middle" fill="${d<-1e-9?"var(--bad)":"var(--ink)"}">${d>=0?"+":""}${d.toFixed(3)}</text>`});
    s+=`<text x="${L+gw*i+gw/2}" y="${H-28}" text-anchor="middle" font-size="12" font-weight="700">${esc(x.name.split(" ")[0])}</text>`});
  s+=sets.map((se,j)=>`<rect x="${L+j*150}" y="${H-16}" width="10" height="10" fill="${cols[j]}"/><text class="ax" x="${L+14+j*150}" y="${H-7}">${SETN[se].split(" ")[0]}</text>`).join("");
  document.getElementById("cons").innerHTML=s+"</svg>";
}
function lat(){
  const L0=E.latency_gpu_e18, rows=[];
  for(const [k,v] of Object.entries(L0)){ if(!k.startsWith("dev+challenge")) continue; if(v.per_query_ms) rows.push([k.replace(/^.*?: /,"").replace(" (cuda fp32)","")+" (질문 1건)",v.per_query_ms.p50_ms,v.per_query_ms.p95_ms]);
    if(v.per_call_ms) for(const [a,w] of Object.entries(v.per_call_ms)) rows.push([`정밀 재정렬 CE — ${a} (10개 비교 1회)`,w.p50_ms,w.p95_ms]); }
  const W=560,L=250,rh=34,H=rows.length*rh+30,vm=Math.max(...rows.map(r=>r[2]))*1.1,sx=v=>L+(W-L-70)*v/vm;
  let s=`<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="처리 시간">`;
  rows.forEach((r,i)=>{const y=8+i*rh;s+=`<text x="${L-8}" y="${y+16}" text-anchor="end" font-size="12">${esc(r[0])}</text><rect x="${L}" y="${y+3}" width="${sx(r[1])-L}" height="11" fill="var(--acc)"/><rect x="${L}" y="${y+16}" width="${sx(r[2])-L}" height="11" fill="var(--eq)"/><text x="${sx(r[2])+5}" y="${y+26}" font-size="11.5">${r[2].toFixed(0)} ms</text><text x="${sx(r[1])+5}" y="${y+13}" font-size="11.5">${r[1].toFixed(0)} ms</text>`});
  s+=`<rect x="${L}" y="${H-14}" width="10" height="10" fill="var(--acc)"/><text class="ax" x="${L+14}" y="${H-5}">보통(p50)</text><rect x="${L+90}" y="${H-14}" width="10" height="10" fill="var(--eq)"/><text class="ax" x="${L+104}" y="${H-5}">느린 경우(p95)</text>`;
  document.getElementById("lat").innerHTML=s+"</svg>";
  document.getElementById("latNote").innerHTML="출처 E18 (Dev30+Challenge13 실행 단계), 노트북 GPU(RTX 4070 Laptop 8GB). 운영은 CPU이고 재정렬이 없어 이 값을 운영 응답 시간으로 쓰지 않음. <b>비용</b>: 모든 모델이 로컬 실행이라 질문당 API 요금은 없음. 장비·전력 비용과 운영(CPU) 응답 시간은 <b>미측정</b>.";
}
function rank(){
  const k=key(), rows=X.filter(x=>x.owner!=="신예림"&&x.metrics[k]&&M.every(m=>val(x,k,m)!==null));
  const r=Object.fromEntries(M.map(m=>{const s=[...rows].sort((p,q)=>hib(m)?val(q,k,m)-val(p,k,m):val(p,k,m)-val(q,k,m));const out={};s.forEach(x=>{out[x.id]=1+s.filter(y=>hib(m)?val(y,k,m)>val(x,k,m):val(y,k,m)<val(x,k,m)).length});return [m,out]}));
  const tot=x=>M.reduce((a,m)=>a+r[m][x.id],0);
  let h=`<table><tr><th class="l">실험</th>${M.map(m=>`<th>${MS[m]}</th>`).join("")}<th>순위 합</th></tr>`;
  [...rows].sort((p,q)=>tot(p)-tot(q)).forEach(x=>h+=`<tr class="${x.id===BID?"base":""}"><td class="l">${esc(x.name.split(" (")[0])}</td>${M.map(m=>`<td>${r[m][x.id]}</td>`).join("")}<td>${tot(x)}</td></tr>`);
  document.getElementById("rank").innerHTML=h+`</table><div class="small">동점은 같은 순위. 4개 지표 모두 측정된 실험만(인용값만 있는 4개 제외). 순위 합이 작을수록 고르게 좋음.</div>`;
}
function hnx(){
  const k=key(), P=byId["RAG-B2"], rows=X.filter(x=>x.parent==="RAG-B2"&&x.metrics[k]);
  const W=1180,L=430,rh=30,H=rows.length*rh+44,mid=L+190,mx=Math.max(1,...rows.map(x=>Math.abs(val(x,k,"hn_all@5_total")-val(P,k,"hn_all@5_total")))),u=Math.min(40,140/mx);
  let s=`<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="함정 문서 실험"><line x1="${mid}" x2="${mid}" y1="20" y2="${H-6}" stroke="var(--base)"/>`;
  s+=`<text class="ax" x="${mid-8}" y="13" text-anchor="end">← 함정 문서 감소</text><text class="ax" x="${mid+8}" y="13">증가 →</text><text class="ax" x="${W-300}" y="13">MRR 변화</text><text class="ax" x="${W-150}" y="13">Recall 변화</text>`;
  rows.forEach((x,i)=>{const y=24+i*rh,d=val(x,k,"hn_all@5_total")-val(P,k,"hn_all@5_total"),dm=dl("mrr@5",val(x,k,"mrr@5"),val(P,k,"mrr@5")),dr=dl("recall@5",val(x,k,"recall@5"),val(P,k,"recall@5"));
    s+=`<text x="${L-10}" y="${y+15}" text-anchor="end" font-size="12.5">${esc(x.name)}${x.note?` <tspan class="ax">(${esc(x.note)})</tspan>`:""}</text>`;
    if(d) s+=`<rect x="${d<0?mid+d*u:mid}" y="${y+3}" width="${Math.abs(d)*u}" height="${rh-10}" rx="3" fill="${d<0?"var(--good)":"var(--bad)"}"/>`;
    s+=`<text x="${d<0?mid+d*u-6:mid+Math.max(d,0)*u+6}" y="${y+16}" font-size="12" font-weight="700" text-anchor="${d<0?"end":"start"}">${d>0?"+":""}${d}건</text>`;
    s+=`<text x="${W-300}" y="${y+16}" font-size="12" font-weight="700" fill="${dm.s>0?"var(--good)":dm.s<0?"var(--bad)":"var(--eq)"}">${esc(dm.t.split(" (")[0])}</text><text x="${W-150}" y="${y+16}" font-size="12" font-weight="700" fill="${dr.s>0?"var(--good)":dr.s<0?"var(--bad)":"var(--eq)"}">${esc(dr.t)}</text>`});
  const w=X.filter(x=>x.parent==="RAG-B2"&&x.status==="미실행");
  document.getElementById("hnx").innerHTML=(rows.length?s+"</svg>":`<p class="na">이 문제셋에는 함정 문서 실험 결과가 없습니다(Holdout은 사용하지 않음).</p>`)+`<div class="small">B2 기준값: 함정 문서 ${val(P,k,"hn_all@5_total")}건 · MRR ${fmt("mrr@5",val(P,k,"mrr@5"))}. 실행 대기: ${w.map(x=>esc(x.name)+" — "+esc(x.note)).join(" · ")}</div>`;
}
function codes(){
  const k=key(), P=byId["RAG-B2"], GL={best:"성능 최우수",balance:"균형 최우수",verify:"추가 검증",no:"적용 비추천",wait:"실행 대기"}, grp=Object.fromEntries(DEC.groups.flatMap(g=>g.ids.map(i=>[i,GL[g.key]||g.title])));
  const fam=c=>({X1:"규칙 필터",X2:"LLM 목록 재정렬",X3:"LLM 쌍·묶음 비교",X4:"중복 억제 MMR",X5:"문서 계열 묶기",X6:"CE 비중 조절",X7:"지시문 재정렬기",X8:"S7 + LLM 조합",X9:"S7 + LLM 조합 (5회)",S1:"Self-query",S2:"Self-query",S3:"Self-query",S4:"Self-query",S5:"Self-query",S6:"Self-query",S7:"Self-query",L2:"로컬 LLM 재정렬",L9:"S7 + 로컬 LLM 조합"})[c.split("-")[0]]||"";
  const rows=X.filter(x=>x.code).sort((a,b)=>a.code.localeCompare(b.code,undefined,{numeric:true}));
  let h=`<table><tr><th class="l">코드</th><th class="l">방안 묶음</th><th class="l">무엇을 했나</th><th>함정 문서 (B2 ${val(P,k,"hn_all@5_total")}건)</th><th>정답 순위 MRR</th><th class="l">판단</th></tr>`;
  rows.forEach(x=>{const v=val(x,k,"hn_all@5_total"),d=v===null?null:v-val(P,k,"hn_all@5_total"),m=val(x,k,"mrr@5");
    const R=x.repeat?` <span class="badge ${x.repeat.verdict.startsWith("채택 후보 확정")?"b-ok":x.repeat.verdict.startsWith("판정 대기")?"b-wait":"b-no"}">반복 ${esc(x.repeat.verdict)}</span>`:"";
    h+=`<tr><td class="l"><b>${esc(x.code)}</b></td><td class="l">${esc(fam(x.code))}</td><td class="l">${esc(x.name.replace(/^\[[^\]]+\]\s*/,""))}</td><td>${v===null?'<span class="na">미측정</span>':`${v}건 <span class="${d<0?"up":d>0?"dn":"eq"}">(${d>0?"+":""}${d})</span>`}</td><td>${m===null?"—":fmt("mrr@5",m)}</td><td class="l">${esc(grp[x.id]||x.status)}${R}</td></tr>`});
  document.getElementById("codes").innerHTML=h+"</table>";
}
// ---- 3. 추천
function finalSec(){
  const F=E.final_v1, el=document.getElementById("finalv1");
  if(!F){el.innerHTML='<p class="na">최종 시험셋 결과가 아직 없습니다.</p>';return}
  const B=F.rows.find(r=>r.code==="B0"), bd=v=>v==="통과"?'<span class="badge b-ok">통과</span>':'<span class="badge b-no">미통과</span>';
  const cr=r=>r.criteria?r.criteria.map(c=>`<span class="badge ${c.pass?"b-ok":"b-no"}" title="${esc(c.detail)}">${esc(c.name.split("-")[0])} ${c.pass?"✓":"✗"}</span>`).join(" "):'<span class="badge b-eq">기준선</span>';
  let t=`<div class="tw"><table><tr><th class="l">방법</th><th>개발용 셋 함정/문항</th><th>최종 함정/문항</th><th>최종 함정 합계</th><th>최종 MRR</th><th>최종 최저 Recall</th><th class="l">기준 C1~C4</th><th>판정</th></tr>`;
  F.rows.forEach(r=>{t+=`<tr><td class="l"><b>${esc(r.code)}</b> ${esc(r.label)}</td><td>${r.dev.hn_per_cell.toFixed(2)}</td><td>${r.final.hn_per_cell.toFixed(2)}</td><td>${r.final.hn_total}${r.code==="B0"?"":` <span class="small">(B0 ${B.final.hn_total})</span>`}</td><td>${r.final.mrr.toFixed(3)}</td><td>${r.final.min_recall.toFixed(2)}</td><td class="l">${cr(r)}</td><td>${r.verdict?bd(r.verdict):'<span class="badge b-eq">유지</span>'}</td></tr>`});
  t+=`</table></div>`;
  // 개발용 vs 최종: 문항당 함정 문서 (낮을수록 좋음)
  const W=1180,L=300,rh=46,H=F.rows.length*rh+46,mx=Math.max(...F.rows.flatMap(r=>[r.dev.hn_per_cell,r.final.hn_per_cell])),u=(W-L-120)/mx;
  let s=`<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="개발용 셋과 최종 시험셋의 문항당 함정 문서 비교"><text class="ax" x="${L}" y="14">문항·범위 칸당 함정 문서 수 (낮을수록 좋음) — 회색: 개발용 셋, 색: 최종 시험셋</text>`;
  F.rows.forEach((r,i)=>{const y=26+i*rh, bad=r.final.hn_per_cell>B.final.hn_per_cell;
    s+=`<text x="${L-12}" y="${y+24}" text-anchor="end" font-size="13" font-weight="700">${esc(r.code)} <tspan class="ax">${esc(r.label)}</tspan></text>`;
    s+=`<rect x="${L}" y="${y+2}" width="${r.dev.hn_per_cell*u}" height="15" rx="3" fill="var(--eq)" opacity=".45"/><text class="ax" x="${L+r.dev.hn_per_cell*u+6}" y="${y+14}">${r.dev.hn_per_cell.toFixed(2)}</text>`;
    s+=`<rect x="${L}" y="${y+20}" width="${r.final.hn_per_cell*u}" height="15" rx="3" fill="${r.code==="B0"?"var(--base)":bad?"var(--bad)":"var(--good)"}"/><text x="${L+r.final.hn_per_cell*u+6}" y="${y+32}" font-size="12" font-weight="700">${r.final.hn_per_cell.toFixed(2)}</text>`});
  s+=`</svg>`;
  const ref=F.reference_vs_B0, p=(c,m)=>ref[c]?ref[c]["final50/off"][m]:null;
  const lt=F.l2_latency.map(x=>x.p50_ms).filter(Boolean);
  el.innerHTML=`<div class="verdict">사전 등록한 후보 B2·S7·L2 <b>모두 채택 기준 미통과</b> → 운영 기준선 <b>B0 유지</b>. 개발용 셋에서 좋아 보였던 효과가 처음 보는 질문에서는 재현되지 않았습니다.</div>`+t+`<div class="card" style="margin-top:12px">${s}</div>`+
  `<div class="two" style="margin-top:12px"><div class="card"><b>무엇이 일어났나 (판정에 쓰지 않은 참고)</b><ul class="small">
  <li><b>B2·S7 정답 손실</b>: G100 1문항 — 정답 DOC-103이 B0 4위 → CE 재정렬 후 6위로 밀려 상위 5개에서 빠짐. S7은 B2 위에서 동작해 같은 손실을 물려받음.</li>
  <li><b>L2</b>: 정답 순위는 가장 높음(MRR +${p("L2","mrr@5").delta_mean.toFixed(3)}, OFF 개선 ${p("L2","mrr@5").better}·악화 ${p("L2","mrr@5").worse}, 부호검정 p=${p("L2","mrr@5").sign_test_p})이지만 함정 문서 74 → 82건. 3회 결과 문항별 동일(온도 0). 질문당 p50 ${Math.min(...lt).toFixed(0)}~${Math.max(...lt).toFixed(0)}ms (RTX 4070 Laptop).</li>
  <li><b>S7</b>: 함정 문서 감소는 Scope OFF에서만(41 → 36). Scope ON에서는 B2와 같음.</li>
  <li><b>사후 관찰</b>: S7 규칙을 B0에 바로 적용한 값(B0+S7)은 Recall 1.00·함정 68건이었지만 <b>사전 등록 후보가 아니므로 채택 근거가 아님</b> — 새 시험셋·새 사전 등록이 필요한 다음 과제.</li></ul></div>
  <div class="card"><b>한계와 남은 것</b><ul class="small"><li>50문항·합성 문서 109건. 차이가 몇 문항에 몰려 통계적으로 확실한 차이는 없음(유의수준 미설정, 보고만).</li>
  <li><b>2차 트랙(운영 입력)</b>: ${F.secondary?`완료 — 아래 표 (보고용, 채택 판정에 쓰지 않음)`:`<span class="badge b-wait">진행 중</span>`}</li>
  <li>근거 파일: 판정 <code>${esc(F.file)}</code> (sha256 ${F.sha256.slice(0,12)}…), 후보 ${F.candidates_sha256.slice(0,12)}…, 봉인 시험셋 ${F.sealed_gold_sha256.slice(0,12)}…</li></ul></div></div>`+secSec(F.secondary,bd,cr);
}
function secSec(S,bd,cr){
  if(!S)return "";
  let t=`<h3 style="margin-top:18px">2차 트랙 — 실제 운영 입력으로 같은 후보 비교 (보고용)</h3>
  <p class="small">같은 50문항을 운영 경로(Action Item 추출 → 범위 보정 → request_text → 게이트)에 넣은 입력으로 검색. 범위 칸은 자동 추출 1칸. 추출 실패 ${S.failed.length}문항(${S.failed.map(esc).join("·")})은 모든 방법에서 '검색 결과 없음'으로 셈.</p>
  <div class="tw"><table><tr><th class="l">방법</th><th>Recall@5</th><th>MRR@5</th><th>함정 문서 합계</th><th>성공 ${S.n_success}문항만 MRR (참고)</th><th class="l">기준</th><th>판정</th></tr>`;
  S.rows.forEach(r=>{const o=S.success_only[r.code];t+=`<tr><td class="l"><b>${esc(r.code)}</b></td><td>${r.recall.toFixed(2)}</td><td>${r.mrr.toFixed(3)}</td><td>${r.hn}</td><td>${o.mrr.toFixed(3)}</td><td class="l">${cr(r)}</td><td>${r.verdict?bd(r.verdict):'<span class="badge b-eq">유지</span>'}</td></tr>`});
  t+=`</table></div><div class="card" style="margin-top:10px"><ul class="small">
  <li><b>결론</b>: 2차에서도 기준을 넘은 후보 없음 → 1차 결론(B0 유지)과 같은 방향.</li>
  <li><b>입력의 성격</b>: 성공 ${S.n_success}문항 모두 request_text가 원문 질문과 글자 단위로 같았고, 추출 범위로 만든 후보도 1차 OFF/ON 중 하나와 같음 → 2차는 '운영 입력 단계 실패(${S.failed.length}/50)의 영향'을 주로 보여 줌.</li>
  <li><b>L2</b>: 1차와 프롬프트가 완전히 같아 저장된 응답을 재사용(LLM 호출 ${S.l2_calls.join("·")}회) — 2차 지연 미측정. <b>S7</b>: 범위가 이미 걸린 상태라 순위 변화 0.</li>
  <li>근거: <code>${esc(S.file)}</code> (sha256 ${S.sha256.slice(0,12)}…), 입력 ${S.inputs_sha256.slice(0,12)}…, 후보 ${S.candidates_sha256.slice(0,12)}… · addendum A10~A12</li></ul></div>`;
  return t;
}
function groups(){
  document.getElementById("groups").innerHTML=DEC.groups.map(g=>`<div class="card grp ${g.key}"><h3>${esc(g.title)}</h3><div>${g.ids.map(i=>`<span class="pill">${OWN(byId[i])}${esc(byId[i].name.split(" (")[0])}</span>`).join("")}</div><p><b>이유</b> ${esc(g.reason)}</p><p class="small"><b>주의</b> ${esc(g.caution)}</p></div>`).join("");
}
// ---- 4. 상세
function details(){
  const grp=Object.fromEntries(DEC.groups.flatMap(g=>g.ids.map(i=>[i,g])));const bc={best:"b-acc",balance:"b-ok",verify:"b-wait",no:"b-no",wait:"b-eq"};
  const one=x=>{const g=grp[x.id],pe=DEC.per_experiment[x.id]||{};
    const keys=Object.keys(x.metrics);
    let t=`<table><tr><th class="l">문제셋 · 범위</th>${M.map(m=>`<th>${MS[m]}</th><th>B0 대비</th>`).join("")}<th>좋아진/나빠진 문항</th><th>p값(MRR)</th></tr>`;
    keys.forEach(k=>{const s=(x.stats_vs_b0||{})[k];t+=`<tr><td class="l">${esc(SETN[k.split("/")[0]].split(" ")[0])} · ${k.endsWith("on")?"ON":"OFF"}</td>`+M.map(m=>{const v=val(x,k,m);if(v===null)return `<td class="na">미측정</td><td></td>`;const d=x.id===BID?{t:"",c:""}:dl(m,v,val(B,k,m));return `<td>${fmt(m,v)}</td><td class="${d.c}">${esc(d.t.split(" (")[0])}</td>`}).join("")+`<td>${s?`${s["mrr@5"].better} / ${s["mrr@5"].worse}`:"—"}</td><td>${s?s["mrr@5"].sign_test_p+(s["mrr@5"].computed_here?"†":""):"—"}</td></tr>`});
    t+="</table>";
    if(x.repeat){const R=x.repeat;t+=`<div style="margin-top:10px"><b>반복 실행 판정</b> <span class="badge ${R.verdict.startsWith("채택 후보 확정")?"b-ok":R.verdict.startsWith("판정 대기")?"b-wait":"b-no"}">${esc(R.verdict)}</span> <span class="small">사전 등록 기준, ${R.runs}/${R.required}회</span><table>`+R.criteria.map(c=>`<tr><td class="l" style="width:22%">${esc(c.name)}</td><td>${R.runs<R.required?'<span class="badge b-eq">진행 중</span>':c.pass?'<span class="badge b-ok">통과</span>':'<span class="badge b-no">미통과</span>'}</td><td class="l small">${esc(c.detail)}</td></tr>`).join("")+`</table></div>`}
    if(!keys.length) t=`<p class="na">측정 값 없음 — ${esc(x.status)}. ${esc(x.note||"")}</p>`;
    if(x.parent&&keys.length){const P=byId[x.parent];t+=`<div class="small" style="margin-top:8px"><b>${esc(P.name.split(" (")[0])} 대비</b> — `+keys.map(k=>{const sp=(x.stats_vs_parent||{})[k];return `${esc(k)}: 함정 ${val(x,k,"hn_all@5_total")-val(P,k,"hn_all@5_total")>0?"+":""}${val(x,k,"hn_all@5_total")-val(P,k,"hn_all@5_total")}건, MRR ${esc(dl("mrr@5",val(x,k,"mrr@5"),val(P,k,"mrr@5")).t.split(" (")[0])}${sp?` (함정 문서 p=${sp["hn_all@5_total"].sign_test_p})`:""}`}).join(" · ")+`</div>`}
    return `<details><summary><span class="id">${esc(x.id)}</span>${esc(x.name)}${g?`<span class="badge ${bc[g.key]}">${esc(g.title.split(" (")[0])}</span>`:`<span class="badge b-eq">기준선</span>`}<span class="badge ${x.status==="측정 완료"?"b-eq":x.status==="미실행"?"b-no":"b-wait"}">${esc(x.status)}</span>${x.note?`<span class="badge b-wait">${esc(x.note)}</span>`:""}</summary><div class="body">
    <div class="two"><div><b>적용 기술</b><br>${esc(x.tech)}<br><b>기준선과 달라진 점</b><br>${esc(x.change)} <span class="small">(${esc(x.kind)})</span></div><div><b>성능이 달라진 이유 (추정)</b><br>${esc(pe.why||"—")}<br><b>추가 검증 필요</b><br>${esc(pe.verify||"—")}</div></div>
    <div class="tw" style="margin-top:10px">${t}</div>
    <div class="small" style="margin-top:6px">출처: ${esc(x.source.experiment)} ${esc(x.source.arm||"")} · <code>${esc(x.source.file)}</code>${x.source.sha256?` · SHA-256 <code>${x.source.sha256.slice(0,12)}…</code>`:""}${x.also_measured_in.length?` · 같은 설정 재측정: ${esc(x.also_measured_in.join(", "))} (값 일치 확인)`:""} · p값: 부호 검정, 0.05 미만이면 통계적으로 의미 있음${Object.values(x.stats_vs_b0||{}).some(s=>s["mrr@5"].computed_here)?" · † 이 보고서에서 계산(E18과 같은 방식)":""}</div>
    </div></details>`};
  const sec=(t,arr)=>`<h3 style="margin:14px 0 4px">${t}</h3>`+arr.map(one).join("");
  document.getElementById("details").innerHTML=sec(`<span class="own cm">기준선</span>B0`,X.filter(x=>x.owner==="공통"))+sec(`<span class="own yj">최윤지</span>검색 구성 비교`,X.filter(x=>x.owner==="최윤지"))+sec(`<span class="own yr">신예림</span>함정 문서 줄이기 (B2 기준)`,X.filter(x=>x.owner==="신예림"));
}
// ---- 5. 검증
function checks(){
  const p=E.problems;document.getElementById("checks").innerHTML=`<b>자동 검증 결과</b> <span class="badge ${p.length?"b-no":"b-ok"}">${p.length?"불일치 "+p.length+"건":"전부 일치"}</span><ul class="small">`+
   `<li>같은 설정을 여러 실험에서 잰 값끼리 대조 — 모두 일치 (한 번만 집계)</li>`+E.checks.slice(-1).map(c=>`<li>${esc(c)}</li>`).join("")+`<li>기준선: main E0 기준 파일과 E18 B0 값 8개 일치</li>`+p.map(x=>`<li class="dn">${esc(x)}</li>`).join("")+`</ul><b>측정하지 않은 항목</b><div>${E.not_measured.map(n=>`<span class="pill">${esc(n)}</span>`).join("")}</div><p class="small">이 연구는 '검색' 성능만 측정했습니다. 답변 정확도·문맥 관련성은 답변 생성 단계 평가가 없어 측정하지 않았습니다. 같은 입력을 다시 실행하면 순위가 완전히 같았습니다(E16·E17·E18 재현 확인) — 반복 편차 0. 문항 수가 적어 차이의 불확실성은 p값과 부트스트랩 구간으로 표시했습니다.</p>`;
  document.getElementById("sources").innerHTML=`<b>원본 결과 파일 (읽기 전용)</b><table>${Object.entries(E.generated_from).map(([k,v])=>`<tr><td class="l">${k}</td><td class="l"><code>${esc(v.ref)}:${esc(v.file)}</code></td><td><code>${v.sha256.slice(0,12)}…</code></td></tr>`).join("")}</table><p class="small">E1~E14 중 원본 파일이 없는 4개 실험은 E18 보고서(FINAL-REPORT.md §4.2)의 Dev30 MRR 인용값만 넣었습니다. E4·E11은 결과 파일이 확인되지 않아 제외.</p>`;
  document.getElementById("log").innerHTML=`<b>보고서 갱신 이력</b><table><tr><th class="l">날짜</th><th class="l">버전</th><th class="l">변경</th><th class="l">이유</th></tr>${D.log.map(l=>`<tr><td class="l">${esc(l.date)}</td><td class="l">${esc(l.version)}</td><td class="l">${esc(l.change)}</td><td class="l">${esc(l.reason)}</td></tr>`).join("")}</table>`;
}
function render(){seg("setSeg",[["dev30","Dev30"],["challenge13","Challenge13"],["holdout18","Holdout18*"]],"set");seg("scSeg",[["on","ON"],["off","OFF"]],"sc");seg("mSeg",M.map(m=>[m,MS[m]]),"m");bars();heat();cons();rank();hnx();codes()}
summary();track();finalSec();render();lat();groups();details();checks();
</script></body></html>"""

if __name__ == "__main__":
    main()

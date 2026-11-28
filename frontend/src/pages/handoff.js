import { api } from '../api/workspace.js';
import { table } from '../components/common/table.js';
import { empty, exportButton, heading } from '../components/common/heading.js';
import { status } from '../components/common/status.js';
import { auditActions } from '../constants/enums.js';
import { bindForm, notice } from '../hooks/forms.js';
import { escapeHtml as e, shortId, timeText } from '../utils/format.js';

const percent = value => `${(Number(value) * 100).toFixed(1)}%`;

function planTable(plan) {
  return table([
    { key: 'room', label: '地下库房' },
    { key: 'role', label: '本班安排' },
    { key: 'chance', label: '抽中概率' },
    { key: 'ridge_rh', label: '滞后岭回归下一班（%）' },
    { key: 'baseline_rh', label: '最新读数基线下一班（%）' },
  ], plan.items, (row, column, value) => column.key === 'chance' ? e(percent(value)) : e(value));
}

function selectionBlock(selection, issued) {
  return `<h3>选型理由</h3><p>${e(selection?.rationale || '（此计算单未记录选型理由）')}</p>
    ${issued ? `<p class="muted">签发选型 ${e(issued.method)} · 每间常规房抽中概率 ${e(percent(issued.chance))} · 由 ${e(issued.by)} 签发</p>` : ''}`;
}

function comparisonBlock(comparison) {
  const methods = Object.values(comparison.methods);
  return `<h3>回填比较</h3>
    <dl class="metrics">${methods.map(method => `<div><dt>${e(method.method)}漏报</dt>
      <dd>${e(method.missed_estimate)} 间（${e(percent(method.missed_share))}）· 可能 ${e(method.lower)}–${e(method.upper)} 间</dd></div>`).join('')}</dl>
    <p>${e(comparison.decision.rationale)}</p>`;
}

export async function handoffPage(profile, account, id) {
  const [runs, reviews, audit] = await Promise.all([api.runs(), api.reviews(), api.audit()]);
  const completed = runs.filter(run => run.status === 'succeeded');
  const selected = completed.find(run => run.id === id) || completed[0];
  const run = selected && await api.run(selected.id);
  const review = run?.review;
  const plan = run?.result?.inspection;
  const issued = run?.result?.issued;
  const selector = completed.map(item => `<option value="${item.id}" ${item.id === selected?.id ? 'selected' : ''}>${e(item.label)}</option>`).join('');
  const actions = review?.decision === 'approve' ?
    exportButton('/runs/' + run.id + '/handoff.csv', 'handoff.csv', '下载签发清单') : '';

  const signForm = run && account.role === 'reviewer' && !review ? `
    <form id="review-form">
      <p>抽查名单和抽中概率已在计算时落定，签发沿用该名单；同班重试仍用原名单和概率。暂缓可不签发。</p>
      <label>决定<select name="decision"><option value="approve">签发</option><option value="hold">暂缓</option></select></label>
      <label>复核说明<textarea name="note" minlength="2" maxlength="1000" required></textarea></label>
      <div class="form-error" data-error role="alert"></div><button type="submit">保存决定</button>
    </form>` : '';

  const backfillForm = review?.decision === 'approve' && review.readings == null && account.role === 'reviewer' && plan ? `
    <h3>${e(profile.labels.backfill)}</h3>
    <p>下次交班按签发名单逐间回填实测湿度，不填名单外的库房。</p>
    <form id="backfill-form">
      ${plan.items.map(item => `<label>${e(item.room)} 实测相对湿度（%）
        <input type="number" name="${e(item.sample_id)}" min="0" max="100" step="0.1" required></label>`).join('')}
      <div class="form-error" data-error role="alert"></div><button type="submit">保存回填并比较</button>
    </form>` : '';

  const sealed = review ? `<div class="review-record">${status(review.decision)}
      <strong>${e(review.reviewer)}</strong><p>${e(review.note)}</p>
      <p class="muted">${review.samples.length} 条交接样本 · ${e(timeText(review.created_at))}</p></div>` : '';

  return {
    html: heading(profile.labels.handoff, profile.downstream, actions) +
      `<div class="board"><aside class="side"><h2>交接记录</h2>${reviews.map(item => `<a class="version" href="#handoff/${item.run_id}">
        <strong>${e(runs.find(candidate => candidate.id === item.run_id)?.label || shortId(item.run_id))}</strong><span>${status(item.decision)}</span></a>`).join('') || '<p>暂无记录</p>'}</aside>
      <section class="work">
      ${run ? `<label>已完成计算单<select id="choose-review">${selector}</select></label>
      <p><a href="#results/${run.id}">查看完整结果</a></p>
      ${sealed}
      ${selectionBlock(run.result?.selection, issued)}
      ${plan ? `<h3>抽查名单</h3><p>${e(plan.rule)}</p>${planTable(plan)}` : '<p class="muted">此计算单没有保存抽查名单。</p>'}
      ${review?.comparison ? comparisonBlock(review.comparison) : backfillForm}
      ${review ? '' : signForm || '<p>此计算单等待复核员签审。</p>'}` :
        empty('还没有可签审的计算单', '后台完成计算后，复核员可选中样本并记录签审结果。')}
      <h3>审计流水</h3>
      ${audit.length ? table([
        {key:'action',label:'动作'}, {key:'actor',label:'操作者'}, {key:'subject',label:'对象'}, {key:'created_at',label:'时间'},
      ], audit, (row, column, value) => {
        if (column.key === 'action') return e(auditActions[value] || value);
        if (column.key === 'subject') return e(shortId(value));
        if (column.key === 'created_at') return e(timeText(value));
        return e(value);
      }) : '<p class="muted">暂无审计事件。</p>'}</section></div>`,
    mount(root, refresh) {
      const pick = root.querySelector('#choose-review');
      if (pick) pick.onchange = () => { location.hash = '#handoff/' + pick.value; };
      // 同班签发失败后重试：名单和概率存在计算单里，提交仍回读同一份。
      bindForm(root, 'review-form', async data => {
        await api.review(run.id, { decision: data.get('decision'), note: data.get('note') });
        notice('已保存复核决定。');
        refresh();
      });
      bindForm(root, 'backfill-form', async data => {
        const readings = Object.fromEntries(plan.items.map(item => [item.sample_id, Number(data.get(item.sample_id))]));
        const outcome = await api.backfill(run.id, { readings });
        notice(outcome.decision.changed ? `已回填，以后改用${outcome.decision.method}。` : '已回填并比较，沿用原选型。');
        refresh();
      });
    },
  };
}

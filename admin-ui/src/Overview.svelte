<script lang="ts">
  import { Badge } from 'flowbite-svelte';
  import type { Stats } from './api';
  import { bytes, count } from './format';

  let { stats }: { stats: Stats } = $props();
  let failures = $derived(stats.operations.jobs_failed + stats.operations.deletions_failed);
  let pending = $derived(stats.operations.jobs_pending + stats.operations.deletions_pending);
  let maxSignups = $derived(Math.max(1, ...stats.users.daily_signups.map((item) => item.count)));
  let quotas = $derived([
    { label: '미사용', value: stats.storage.usage_distribution.unused },
    { label: '낮음', value: stats.storage.usage_distribution.low },
    { label: '보통', value: stats.storage.usage_distribution.medium },
    { label: '높음', value: stats.storage.usage_distribution.high },
  ]);
  let subscriptions = $derived([
    { label: '활성', value: stats.subscriptions.by_status.active },
    { label: '체험', value: stats.subscriptions.by_status.trialing },
    { label: '결제 유예', value: stats.subscriptions.by_status.past_due },
    { label: '해지', value: stats.subscriptions.by_status.canceled },
    { label: '만료', value: stats.subscriptions.by_status.expired },
  ]);
</script>

<div class="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
  <section class="rounded-xl border border-slate-200 bg-white p-5">
    <h2 class="text-sm font-medium text-slate-600">활성 회원</h2>
    <p class="mt-2 text-3xl font-semibold tracking-tight tabular-nums">{count(stats.users.active_users)}<span class="ml-1 text-base font-medium">명</span></p>
    <p class="mt-3 text-sm text-slate-600">전체 {count(stats.users.total_users)}명 · 삭제 중 {count(stats.users.deleting_users)}명</p>
    <p class="mt-1 text-sm text-slate-600">활성 세션 {count(stats.users.active_sessions)}개 ({count(stats.users.active_session_users)}명)</p>
  </section>
  <section class="rounded-xl border border-slate-200 bg-white p-5">
    <h2 class="text-sm font-medium text-slate-600">Pro 회원</h2>
    <p class="mt-2 text-3xl font-semibold tracking-tight tabular-nums">{count(stats.subscriptions.pro_users)}<span class="ml-1 text-base font-medium">명</span></p>
    <p class="mt-3 text-sm text-slate-600">Free {count(stats.subscriptions.free_users)}명 · 전환율 {count(stats.subscriptions.pro_conversion_rate)}%</p>
    <p class="mt-1 text-sm text-slate-600">7일 내 만료 {count(stats.subscriptions.expiring_7d)}명</p>
  </section>
  <section class="rounded-xl border border-slate-200 bg-white p-5">
    <h2 class="text-sm font-medium text-slate-600">저장소 사용량</h2>
    <p class="mt-2 text-3xl font-semibold tracking-tight tabular-nums">{bytes(stats.storage.total_blob_bytes)}</p>
    <p class="mt-3 text-sm text-slate-600">첨부 파일 {count(stats.storage.total_blobs)}개 · 연결 {count(stats.storage.linked_blobs)}개</p>
    <p class="mt-1 text-sm text-slate-600">활성 엔트리 {count(stats.storage.active_entries)}개 · 삭제 {count(stats.storage.deleted_entries)}개</p>
  </section>
  <section class="rounded-xl border border-slate-200 bg-white p-5">
    <div class="flex items-center justify-between gap-2"><h2 class="text-sm font-medium text-slate-600">운영 작업</h2><Badge color={failures ? 'red' : 'green'}>{failures ? '확인 필요' : '정상'}</Badge></div>
    <p class="mt-2 text-3xl font-semibold tracking-tight tabular-nums">{count(pending)}<span class="ml-1 text-base font-medium">건 대기</span></p>
    <a href="#operations" class="mt-3 inline-block text-sm font-medium text-primary-800 hover:underline">실패 {count(failures)}건 · 운영 작업 보기 <span aria-hidden="true">→</span></a>
  </section>
</div>

<div class="mt-5 grid items-start gap-5 xl:grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)]">
  <section class="rounded-xl border border-slate-200 bg-white p-5" aria-labelledby="signups-title">
    <h2 id="signups-title" class="font-semibold">최근 가입</h2>
    <p class="mt-2 text-sm text-slate-600">24시간 {count(stats.users.joined_24h)}명 · 7일 {count(stats.users.joined_7d)}명 · 30일 {count(stats.users.joined_30d)}명</p>
    <ul class="mt-4 space-y-2">
      {#each stats.users.daily_signups as item (item.date)}
        <li class="grid grid-cols-[3.5rem_1fr_3rem] items-center gap-3 text-xs tabular-nums">
          <time datetime={item.date}>{item.date.slice(5)}</time>
          <meter class="h-2 w-full" min="0" max={maxSignups} value={item.count} aria-label={`${item.date} 가입자: ${item.count}명`}>{item.count}</meter>
          <span class="text-right text-slate-600">{count(item.count)}명</span>
        </li>
      {/each}
    </ul>
    <p class="mt-4 border-t border-slate-100 pt-3 text-sm text-slate-600">금고 등록 {count(stats.users.vault_registered_users)}명 ({count(stats.users.vault_registration_rate)}%)</p>
  </section>

  <div class="grid gap-5 sm:grid-cols-2">
    <section class="rounded-xl border border-slate-200 bg-white p-5">
      <h2 class="font-semibold">구독 상태</h2>
      <dl class="mt-3 divide-y divide-slate-100 text-sm">
        {#each subscriptions as item (item.label)}
          <div class="flex justify-between gap-3 py-2"><dt class="text-slate-600">{item.label}</dt><dd>{count(item.value)}</dd></div>
        {/each}
        <div class="flex justify-between gap-3 py-2"><dt class="text-slate-600">해지 예약</dt><dd>{count(stats.subscriptions.cancel_scheduled)}</dd></div>
      </dl>
    </section>
    <section class="rounded-xl border border-slate-200 bg-white p-5">
      <h2 class="font-semibold">저장 한도 사용 구간</h2>
      <dl class="mt-3 divide-y divide-slate-100 text-sm">
        {#each quotas as item (item.label)}
          <div class="flex justify-between gap-3 py-2"><dt class="text-slate-600">{item.label}</dt><dd>{count(item.value)}명</dd></div>
        {/each}
      </dl>
      <p class="mt-3 text-xs text-slate-600">변경 이력 {count(stats.storage.journal_changes)}건 · 활성 스냅샷 {count(stats.storage.active_snapshots)}개</p>
    </section>
  </div>
</div>

<style>
  meter::-webkit-meter-bar { background: #e2e8f0; border: 0; border-radius: 1rem; }
  meter::-webkit-meter-optimum-value { background: #3b82f6; }
  meter::-moz-meter-bar { background: #3b82f6; }
</style>

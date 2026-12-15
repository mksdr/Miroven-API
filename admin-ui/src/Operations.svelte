<script lang="ts">
  import { Alert, Badge, Button, Table, TableBody, TableBodyCell, TableBodyRow, TableHead, TableHeadCell } from 'flowbite-svelte';
  import { tick } from 'svelte';
  import { errorMessage, type AdminApi, type FailedDeletion, type Stats } from './api';
  import { count, date } from './format';

  let { api, operations, refresh, refreshing }: {
    api: AdminApi;
    operations: Stats['operations'];
    refresh: () => Promise<boolean>;
    refreshing: boolean;
  } = $props();

  let target = $state<FailedDeletion>();
  let busy = $state(false);
  let notice = $state('');
  let error = $state('');
  let queued = $state<string[]>([]);
  let heading = $state<HTMLHeadingElement>();
  let failuresHeading = $state<HTMLHeadingElement>();
  let confirmation = $state<HTMLDivElement>();
  let trigger: HTMLButtonElement | undefined;
  let visible = $derived(operations.failed_deletions.filter(({ deletion_id }) => !queued.includes(deletion_id)));

  async function select(item: FailedDeletion, button: HTMLButtonElement) {
    trigger = button;
    target = item;
    notice = '';
    error = '';
    await tick();
    heading?.focus();
  }

  async function cancel() {
    target = undefined;
    error = '';
    await tick();
    if (trigger?.isConnected) trigger.focus();
  }

  async function retry() {
    if (!target || busy) return;
    const id = target.deletion_id;
    busy = true;
    error = '';
    try {
      await api.retryDeletion(id);
      const focused = document.activeElement;
      const restoreFocus = focused === document.body || confirmation?.contains(focused);
      queued = [...queued, id];
      target = undefined;
      notice = '삭제 작업을 다시 대기열에 넣었습니다.';
      await tick();
      if (restoreFocus) failuresHeading?.focus();
      if (await refresh()) queued = [];
    } catch (failure) {
      error = errorMessage(failure, '삭제 작업을 재시도하지 못했습니다.');
    } finally {
      busy = false;
    }
  }
</script>

<div class="grid gap-4 md:grid-cols-2">
  <section class="rounded-xl border border-slate-200 bg-white p-5">
    <h2 class="font-semibold">메일 작업</h2>
    <dl class="mt-4 grid grid-cols-3 gap-3 text-sm">
      <div><dt class="text-slate-600">대기</dt><dd class="mt-1 text-xl font-semibold tabular-nums">{count(operations.jobs_pending)}</dd></div>
      <div><dt class="text-slate-600">실패</dt><dd class="mt-1 text-xl font-semibold tabular-nums" class:text-red-700={operations.jobs_failed > 0}>{count(operations.jobs_failed)}</dd></div>
      <div><dt class="text-slate-600">완료</dt><dd class="mt-1 text-xl font-semibold tabular-nums">{count(operations.jobs_complete)}</dd></div>
    </dl>
    <p class="mt-4 text-xs text-slate-600">가장 오래된 대기 작업 {date(operations.oldest_pending_job_at)}</p>
  </section>
  <section class="rounded-xl border border-slate-200 bg-white p-5">
    <h2 class="font-semibold">계정 삭제 작업</h2>
    <dl class="mt-4 grid grid-cols-3 gap-3 text-sm">
      <div><dt class="text-slate-600">대기</dt><dd class="mt-1 text-xl font-semibold tabular-nums">{count(operations.deletions_pending)}</dd></div>
      <div><dt class="text-slate-600">실패</dt><dd class="mt-1 text-xl font-semibold tabular-nums" class:text-red-700={operations.deletions_failed > 0}>{count(operations.deletions_failed)}</dd></div>
      <div><dt class="text-slate-600">완료</dt><dd class="mt-1 text-xl font-semibold tabular-nums">{count(operations.deletions_complete)}</dd></div>
    </dl>
    <p class="mt-4 text-xs text-slate-600">활성 요청 제한 구간 {count(operations.active_rate_windows)}개 · 최대 요청 수 {count(operations.max_rate_window_count)}회</p>
  </section>
</div>

<section class="mt-5 rounded-xl border border-slate-200 bg-white" aria-labelledby="failures-title">
  <div class="flex flex-wrap items-center gap-3 border-b border-slate-200 p-5">
    <h2 id="failures-title" bind:this={failuresHeading} tabindex="-1" class="font-semibold">실패한 계정 삭제</h2>
    <Badge color={operations.deletions_failed ? 'red' : 'gray'}>실패 {count(operations.deletions_failed)}건</Badge>
  </div>
  {#if notice}<p class="mx-5 mt-4 rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-900" role="status">{notice}</p>{/if}
  {#if operations.deletions_failed > operations.failed_deletions.length}
    <p class="px-5 pt-4 text-xs text-slate-600">API가 반환하는 최대 20건을 표시합니다.</p>
  {/if}
  {#if visible.length}
    <div class="overflow-x-auto">
      <Table hoverable>
        <TableHead><TableHeadCell>작업 및 대상 계정</TableHeadCell><TableHeadCell>시도 횟수</TableHeadCell><TableHeadCell>실행 가능 시각</TableHeadCell><TableHeadCell>만료</TableHeadCell><TableHeadCell>작업</TableHeadCell></TableHead>
        <TableBody>
          {#each visible as item (item.deletion_id)}
            <TableBodyRow>
              <TableBodyCell>
                <p class="font-mono text-xs break-all text-slate-900">{item.deletion_id}</p>
                <p class="mt-1 font-mono text-xs break-all">{item.user_id ?? '계정 식별자 없음'}</p>
              </TableBodyCell>
              <TableBodyCell>{count(item.attempts)}회</TableBodyCell>
              <TableBodyCell class="whitespace-nowrap">{date(item.available_at)}</TableBodyCell>
              <TableBodyCell class="whitespace-nowrap">{date(item.expires_at)}</TableBodyCell>
              <TableBodyCell><Button size="xs" color="alternative" aria-label={`작업 ${item.deletion_id} 재시도 검토`} disabled={busy || refreshing} onclick={(event: MouseEvent) => select(item, event.currentTarget as HTMLButtonElement)}>재시도 검토</Button></TableBodyCell>
            </TableBodyRow>
          {/each}
        </TableBody>
      </Table>
    </div>
  {:else}
    <p class="p-5 text-sm text-slate-600">표시할 실패 항목이 없습니다.</p>
  {/if}

  {#if target}
    <div bind:this={confirmation} class="space-y-3 border-t border-slate-200 p-5">
      <h3 bind:this={heading} tabindex="-1" class="font-semibold">삭제 재시도 확인</h3>
      <p class="text-sm break-all text-slate-700">작업 {target.deletion_id}를 대기열에 다시 넣습니다.</p>
      {#if error}<div role="alert"><Alert color="red">{error}</Alert></div>{/if}
      <div class="flex gap-2">
        <Button size="sm" color="alternative" disabled={busy} onclick={cancel}>취소</Button>
        <Button size="sm" color="red" disabled={busy || refreshing || !visible.some(({ deletion_id }) => deletion_id === target?.deletion_id)} onclick={retry}>{busy ? '요청 중' : '삭제 재시도'}</Button>
      </div>
    </div>
  {/if}
</section>

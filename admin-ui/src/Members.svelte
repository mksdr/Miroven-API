<script lang="ts">
  import { Alert, Badge, Button, Input, Label, Select, Spinner, Table, TableBody, TableBodyCell, TableBodyRow, TableHead, TableHeadCell } from 'flowbite-svelte';
  import { onMount, tick } from 'svelte';
  import { type AdminApi, type Member, type MemberQuery, type Subscription, errorMessage } from './api';
  import { bytes, count, date } from './format';
  import MemberEditor from './MemberEditor.svelte';

  let { api }: { api: AdminApi } = $props();
  let search = $state('');
  let committedSearch = '';
  let plan = $state<NonNullable<MemberQuery['plan']>>('all');
  let sort = $state<NonNullable<MemberQuery['sort']>>('created_desc');
  let offset = $state(0);
  const limit = 20;
  const maxOffset = 100_000;
  let total = $state(0);
  let members = $state<Member[]>([]);
  let member = $state<Member>();
  let loading = $state(false);
  let loadingMember = $state(false);
  let editing = $state(false);
  let saving = $state(false);
  let listError = $state('');
  let detailError = $state('');
  let selectedId = $state('');
  let searchInput = $state<HTMLInputElement>();
  let panelHeading = $state<HTMLHeadingElement>();
  let selectedButton: HTMLButtonElement | undefined;
  let listRequest: AbortController | undefined;
  let detailRequest: AbortController | undefined;

  const plans = [
    { value: 'all', name: '전체 플랜' }, { value: 'free', name: 'Free' }, { value: 'pro', name: 'Pro' },
  ];
  const sorts = [
    { value: 'created_desc', name: '최근 가입순' }, { value: 'created_asc', name: '오래된 가입순' },
    { value: 'storage_desc', name: '저장소 사용량순' }, { value: 'entries_desc', name: '엔트리 수순' },
  ];

  onMount(() => {
    void loadMembers();
    return () => {
      listRequest?.abort();
      detailRequest?.abort();
    };
  });

  async function loadMembers(nextOffset = offset, keepRows = false) {
    listRequest?.abort();
    const request = new AbortController();
    listRequest = request;
    listError = '';
    loading = true;
    offset = nextOffset;
    if (!keepRows) members = [];
    try {
      const result = await api.members({ q: committedSearch, plan, sort, offset, limit }, request.signal);
      if (request.signal.aborted) return;
      if (offset > 0 && offset >= result.total) {
        await loadMembers(Math.max(0, Math.floor((result.total - 1) / limit) * limit), keepRows);
        return;
      }
      members = result.items;
      total = result.total;
    } catch (error) {
      if (!request.signal.aborted) listError = errorMessage(error, '회원 목록을 불러오지 못했습니다.');
    } finally {
      if (listRequest === request) loading = false;
    }
  }

  async function openMember(id: string, trigger?: HTMLButtonElement) {
    if (id === selectedId && (member || loadingMember)) {
      if (trigger) selectedButton = trigger;
      panelHeading?.focus();
      return;
    }
    if (editing && !window.confirm('저장하지 않은 변경사항을 버리고 다른 회원을 열까요?')) return;
    await loadMember(id, trigger);
  }

  async function loadMember(id: string, trigger?: HTMLButtonElement) {
    detailRequest?.abort();
    const request = new AbortController();
    detailRequest = request;
    selectedId = id;
    if (trigger) selectedButton = trigger;
    detailError = '';
    member = undefined;
    editing = false;
    loadingMember = true;
    await tick();
    if (!request.signal.aborted) panelHeading?.focus();
    try {
      const result = await api.member(id, request.signal);
      if (!request.signal.aborted) member = result;
    } catch (error) {
      if (!request.signal.aborted) detailError = errorMessage(error, '회원 정보를 불러오지 못했습니다.');
    } finally {
      if (detailRequest === request) loadingMember = false;
    }
  }

  async function closeMember() {
    if (editing && !window.confirm('저장하지 않은 변경사항을 버리고 회원 상세를 닫을까요?')) return;
    detailRequest?.abort();
    member = undefined;
    editing = false;
    selectedId = '';
    loadingMember = false;
    await tick();
    (selectedButton?.isConnected ? selectedButton : searchInput)?.focus();
  }

  function submitSearch(event: SubmitEvent) {
    event.preventDefault();
    committedSearch = search.trim();
    void loadMembers(0);
  }

  async function changeResults(nextOffset: number) {
    await tick();
    void loadMembers(nextOffset);
  }

  async function save(subscription: Subscription): Promise<Member> {
    saving = true;
    try {
      const updated = await api.saveMember(selectedId, subscription);
      member = updated;
      members = members
        .map((row) => row.user_id === updated.user_id ? updated : row)
        .filter((row) => plan === 'all' || row.plan === plan);
      void loadMembers(offset, true);
      return updated;
    } finally {
      saving = false;
    }
  }
</script>

<div class="grid items-start gap-5 {selectedId ? 'xl:grid-cols-[minmax(0,1fr)_minmax(22rem,26rem)]' : ''}">
  <section class="min-w-0 rounded-xl border border-slate-200 bg-white" aria-label="회원 검색 결과">
    <form class="flex flex-wrap items-end gap-3 border-b border-slate-200 p-4 sm:p-5" onsubmit={submitSearch}>
      <div class="min-w-52 flex-1">
        <Label for="member-search" class="mb-1.5">이메일 또는 UUID</Label>
        <Input id="member-search" type="search" maxlength={320} bind:value={search} bind:elementRef={searchInput} disabled={saving} />
      </div>
      <Button type="submit" disabled={saving}>검색</Button>
      <div class="min-w-28">
        <Label for="plan-filter" class="mb-1.5">플랜</Label>
        <Select id="plan-filter" items={plans} bind:value={plan} onchange={() => changeResults(0)} disabled={saving} />
      </div>
      <div class="min-w-32">
        <Label for="member-sort" class="mb-1.5">정렬</Label>
        <Select id="member-sort" items={sorts} bind:value={sort} onchange={() => changeResults(0)} disabled={saving} />
      </div>
    </form>

    {#if listError}<div class="p-4" role="alert"><Alert color="red">{listError} <Button size="xs" color="alternative" onclick={() => loadMembers()} disabled={saving}>다시 시도</Button></Alert></div>{/if}
    {#if members.length}
      <div class="overflow-x-auto" aria-busy={loading}>
        <Table hoverable>
          <TableHead><TableHeadCell>회원</TableHeadCell><TableHeadCell>플랜</TableHeadCell><TableHeadCell>저장소 사용량</TableHeadCell><TableHeadCell>가입일</TableHeadCell></TableHead>
          <TableBody>
            {#each members as row (row.user_id)}
              <TableBodyRow class={selectedId === row.user_id ? 'bg-primary-50' : ''}>
                <TableBodyCell>
                  <button type="button" class="text-left font-medium break-all text-primary-800 hover:underline disabled:opacity-60" aria-expanded={selectedId === row.user_id} aria-controls={selectedId === row.user_id ? 'member-panel' : undefined} disabled={saving}
                    onclick={(event) => openMember(row.user_id, event.currentTarget)}>{row.email}</button>
                  {#if row.deleting_at}<div class="mt-1"><Badge color="red">삭제 중</Badge></div>{/if}
                </TableBodyCell>
                <TableBodyCell><Badge color={row.plan === 'pro' ? 'blue' : 'gray'}>{row.plan === 'pro' ? 'Pro' : 'Free'}</Badge></TableBodyCell>
                <TableBodyCell class="whitespace-nowrap tabular-nums">{bytes(row.storage_bytes)} <span class="text-slate-500">/ {bytes(row.storage_limit_bytes)}</span></TableBodyCell>
                <TableBodyCell class="whitespace-nowrap">{date(row.created_at)}</TableBodyCell>
              </TableBodyRow>
            {/each}
          </TableBody>
        </Table>
      </div>
    {:else if loading}
      <p class="flex items-center gap-2 p-6 text-sm text-slate-600" role="status"><Spinner size="4" /> 회원 목록을 불러오는 중입니다.</p>
    {:else if !listError}
      <p class="p-6 text-sm text-slate-600">검색 조건에 맞는 회원이 없습니다.</p>
    {/if}

    {#if members.length}
      <div class="flex flex-wrap items-center justify-between gap-3 border-t border-slate-200 p-4 text-sm text-slate-600">
        <span>{count(offset + 1)}–{count(offset + members.length)} / {count(total)}명</span>
        <div class="flex gap-2" aria-label="회원 목록 페이지 이동">
          <Button color="alternative" size="xs" disabled={!offset || loading || saving} onclick={() => changeResults(offset - limit)}>이전</Button>
          <Button color="alternative" size="xs" disabled={offset + limit >= total || offset + limit > maxOffset || loading || saving} onclick={() => changeResults(offset + limit)}>다음</Button>
        </div>
      </div>
    {/if}
  </section>

  {#if selectedId}
    <section id="member-panel" aria-labelledby="member-title" class="min-w-0 rounded-xl border border-slate-200 bg-white">
      <div class="flex items-center justify-between gap-3 border-b border-slate-200 px-5 py-4">
        <h2 id="member-title" bind:this={panelHeading} tabindex="-1" class="font-semibold">회원 상세</h2>
        <Button size="xs" color="alternative" onclick={() => closeMember()} disabled={saving}>닫기</Button>
      </div>
      {#if loadingMember}
        <p class="flex items-center gap-2 p-5 text-sm text-slate-600" role="status"><Spinner size="4" /> 회원 정보를 불러오는 중입니다.</p>
      {:else if detailError}
        <div class="p-5" role="alert"><Alert color="red">{detailError} <Button size="xs" color="alternative" onclick={() => openMember(selectedId)}>다시 시도</Button></Alert></div>
      {:else if member}
        {#key member.user_id}
          <MemberEditor {member} {save} reload={() => loadMember(selectedId)} bind:editing />
        {/key}
      {/if}
    </section>
  {/if}
</div>

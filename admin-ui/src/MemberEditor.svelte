<script lang="ts">
  import { Alert, Badge, Button, Checkbox, Input, Label, Select, Textarea } from 'flowbite-svelte';
  import { tick } from 'svelte';
  import { ApiFailure, errorMessage, type Member, type Subscription } from './api';
  import { bytes, count, date } from './format';

  let { member, save, reload, editing = $bindable(false) }: {
    member: Member;
    save: (subscription: Subscription) => Promise<Member>;
    reload: () => void;
    editing?: boolean;
  } = $props();

  const statuses = [
    { value: 'active', name: '활성' }, { value: 'trialing', name: '체험' },
    { value: 'past_due', name: '결제 유예' }, { value: 'canceled', name: '해지' },
    { value: 'expired', name: '만료' },
  ];
  const plans = [{ value: 'free', name: 'Free' }, { value: 'pro', name: 'Pro' }];
  const units = [{ value: 1, name: 'B' }, { value: 1024 ** 2, name: 'MiB' }, { value: 1024 ** 3, name: 'GiB' }];

  type Draft = {
    plan: Subscription['plan'];
    status: Subscription['status'];
    start: string;
    end: string;
    quota: number | undefined;
    unit: number;
    entries: number | undefined;
    cancel: boolean;
    provider: string;
    note: string;
    expectedUpdatedAt: Member['subscription_updated_at'];
  };

  let draft = $state<Draft>();
  let review = $state<Subscription>();
  let error = $state('');
  let saved = $state(false);
  let saving = $state(false);
  let conflict = $state(false);
  let heading = $state<HTMLHeadingElement>();
  let editButton = $state<HTMLButtonElement>();
  let reviewHeading = $state<HTMLHeadingElement>();
  let reloadButton = $state<HTMLButtonElement>();

  function localInput(iso: string | null) {
    if (!iso) return '';
    const value = new Date(iso);
    return new Date(value.getTime() - value.getTimezoneOffset() * 60_000).toISOString().slice(0, 16);
  }

  function timestamp(input: string, original: string | null) {
    if (input === localInput(original)) return original;
    return input ? new Date(input).toISOString() : null;
  }

  const planName = (plan: Member['plan']) => plan === 'pro' ? 'Pro' : 'Free';
  const statusName = (status: Subscription['status']) => statuses.find(({ value }) => value === status)?.name ?? status;
  const quotaLabel = (value?: number | null) => value == null ? '플랜 기본값' : bytes(value);
  const reviewQuota = (value?: number | null) => value != null && value >= 1024
    ? `${bytes(value)} (${count(value)} B)`
    : quotaLabel(value);
  const entryLabel = (value?: number | null) => value == null ? '플랜 기본값' : `${count(value)}개`;
  const textLabel = (value?: string | null) => value || '—';

  let changes = $derived(review ? [
    { label: '설정 플랜', before: planName(member.configured_plan), after: planName(review.plan) },
    { label: '설정 구독 상태', before: statusName(member.configured_subscription_status), after: statusName(review.status) },
    { label: '기간 시작', before: date(member.current_period_start), after: date(review.current_period_start ?? null), changed: member.current_period_start !== review.current_period_start },
    { label: '기간 종료', before: date(member.current_period_end), after: date(review.current_period_end ?? null), changed: member.current_period_end !== review.current_period_end },
    { label: '저장소 개별 한도', before: reviewQuota(member.storage_quota_override_bytes), after: reviewQuota(review.storage_quota_override_bytes), changed: member.storage_quota_override_bytes !== review.storage_quota_override_bytes },
    { label: '엔트리 개별 한도', before: entryLabel(member.max_entries_override), after: entryLabel(review.max_entries_override) },
    { label: '주기 종료 시 해지', before: member.cancel_at_period_end ? '예약' : '없음', after: review.cancel_at_period_end ? '예약' : '없음' },
    { label: '부여 경로', before: member.provider, after: review.provider },
    { label: '관리자 메모', before: textLabel(member.note), after: textLabel(review.note) },
  ].filter((change) => change.changed ?? change.before !== change.after) : []);

  async function edit() {
    const currentQuota = member.storage_quota_override_bytes;
    const unit = currentQuota && currentQuota % (1024 ** 2) !== 0 ? 1 : 1024 ** 2;
    draft = {
      plan: member.configured_plan,
      status: member.configured_subscription_status,
      start: localInput(member.current_period_start),
      end: localInput(member.current_period_end),
      quota: currentQuota == null ? undefined : currentQuota / unit,
      unit,
      entries: member.max_entries_override ?? undefined,
      cancel: member.cancel_at_period_end,
      provider: member.provider,
      note: member.note ?? '',
      expectedUpdatedAt: member.subscription_updated_at,
    };
    editing = true;
    error = '';
    saved = false;
    await tick();
    heading?.focus();
  }

  async function cancel() {
    draft = undefined;
    review = undefined;
    editing = false;
    error = '';
    await tick();
    editButton?.focus();
  }

  function preset(days: number) {
    if (!draft) return;
    draft.end = days ? localInput(new Date(Date.now() + days * 86_400_000).toISOString()) : '';
    if (days) {
      draft.plan = 'pro';
      draft.status = 'active';
    }
  }

  async function prepareReview(event: SubmitEvent) {
    event.preventDefault();
    if (!draft) return;
    error = '';
    const quota = draft.quota == null ? null : draft.quota * draft.unit;
    if (quota !== null && (!Number.isSafeInteger(quota) || quota < 1 || quota > 1024 ** 4)) {
      error = '저장소 개별 한도를 1바이트 이상, 1 TiB 이하의 값으로 입력하세요.';
      return;
    }
    const start = timestamp(draft.start, member.current_period_start);
    const end = timestamp(draft.end, member.current_period_end);
    if (start && end && new Date(end) <= new Date(start)) {
      error = '구독 종료는 시작보다 늦어야 합니다.';
      return;
    }
    review = {
      plan: draft.plan,
      status: draft.status,
      storage_quota_override_bytes: quota,
      max_entries_override: draft.entries ?? null,
      current_period_start: start,
      current_period_end: end,
      cancel_at_period_end: draft.cancel,
      provider: draft.provider.trim(),
      note: draft.note.trim() || null,
      expected_subscription_updated_at: draft.expectedUpdatedAt,
    };
    await tick();
    reviewHeading?.focus();
  }

  async function backToEdit() {
    review = undefined;
    error = '';
    await tick();
    heading?.focus();
  }

  async function apply() {
    if (!review || !changes.length || saving || conflict) return;
    saving = true;
    error = '';
    try {
      await save(review);
      draft = undefined;
      review = undefined;
      editing = false;
      saved = true;
      await tick();
      editButton?.focus();
    } catch (failure) {
      conflict = failure instanceof ApiFailure && failure.code === 'subscription_version_conflict';
      if (conflict) {
        await tick();
        reloadButton?.focus();
      } else {
        error = errorMessage(failure, '구독과 쿼터를 저장하지 못했습니다.');
      }
    } finally {
      saving = false;
    }
  }
</script>

<div class="space-y-5 p-5">
  <div>
    <p class="font-semibold break-all">{member.email}</p>
    <p class="mt-1 font-mono text-xs break-all text-slate-600">{member.user_id}</p>
    <div class="mt-3 flex flex-wrap gap-2">
      <Badge color={member.plan === 'pro' ? 'blue' : 'gray'}>{planName(member.plan)}</Badge>
      <Badge color="gray">{statusName(member.subscription_status)}</Badge>
      {#if member.deleting_at}<Badge color="red">삭제 중</Badge>{/if}
    </div>
  </div>

  <dl class="divide-y divide-slate-100 rounded-lg border border-slate-200 text-sm">
    <div class="flex flex-wrap justify-between gap-x-3 gap-y-1 px-3 py-2.5"><dt class="text-slate-600">저장소 사용량 / 적용 한도</dt><dd class="font-medium">{bytes(member.storage_bytes)} / {bytes(member.storage_limit_bytes)}</dd></div>
    <div class="flex flex-wrap justify-between gap-x-3 gap-y-1 px-3 py-2.5"><dt class="text-slate-600">엔트리 수 / 적용 한도</dt><dd class="font-medium">{count(member.entries)} / {count(member.entry_limit)}</dd></div>
    <div class="flex flex-wrap justify-between gap-x-3 gap-y-1 px-3 py-2.5"><dt class="text-slate-600">저장소 개별 한도</dt><dd>{quotaLabel(member.storage_quota_override_bytes)}</dd></div>
    <div class="flex flex-wrap justify-between gap-x-3 gap-y-1 px-3 py-2.5"><dt class="text-slate-600">엔트리 개별 한도</dt><dd>{entryLabel(member.max_entries_override)}</dd></div>
    <div class="flex flex-wrap justify-between gap-x-3 gap-y-1 px-3 py-2.5"><dt class="text-slate-600">설정 플랜 / 만료</dt><dd>{planName(member.configured_plan)} / {date(member.current_period_end)}</dd></div>
  </dl>

  <details class="rounded-lg border border-slate-200 px-3 py-2.5 text-sm">
    <summary class="cursor-pointer font-medium text-slate-700">계정 및 구독 정보</summary>
    <dl class="mt-2 divide-y divide-slate-100">
      <div class="flex flex-wrap justify-between gap-x-3 gap-y-1 py-2"><dt class="text-slate-600">가입일</dt><dd>{date(member.created_at)}</dd></div>
      <div class="flex flex-wrap justify-between gap-x-3 gap-y-1 py-2"><dt class="text-slate-600">금고</dt><dd>{member.has_vault ? '등록됨' : '미등록'}</dd></div>
      <div class="flex flex-wrap justify-between gap-x-3 gap-y-1 py-2"><dt class="text-slate-600">활성 세션</dt><dd>{count(member.active_sessions)}개</dd></div>
      <div class="flex flex-wrap justify-between gap-x-3 gap-y-1 py-2"><dt class="text-slate-600">주기 종료 시 해지</dt><dd>{member.cancel_at_period_end ? '예약' : '없음'}</dd></div>
      <div class="flex flex-wrap justify-between gap-x-3 gap-y-1 py-2"><dt class="text-slate-600">부여 경로</dt><dd>{member.provider}</dd></div>
      {#if member.note}
        <div class="py-2"><dt class="text-slate-600">관리자 메모</dt><dd class="mt-1 break-words whitespace-pre-wrap">{member.note}</dd></div>
      {/if}
    </dl>
  </details>

  {#if saved}<p class="rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-900" role="status">구독 및 쿼터 설정을 저장했습니다.</p>{/if}
  {#if error}<div role="alert"><Alert color="red">{error}</Alert></div>{/if}
  {#if conflict}
    <div role="alert"><Alert color="red">이 구독이 다른 요청에서 변경되었습니다. 최신 값을 불러온 뒤 다시 편집하세요.</Alert></div>
    <button type="button" bind:this={reloadButton} onclick={reload} class="rounded-lg border border-slate-300 px-5 py-2.5 text-sm font-medium hover:bg-slate-50">초안을 버리고 최신 값 열기</button>
  {/if}

  {#if review}
    <section class="space-y-4" aria-labelledby="review-heading">
      <h3 id="review-heading" bind:this={reviewHeading} tabindex="-1" class="font-semibold">변경 내용 확인</h3>
      <p class="text-sm break-all text-slate-600">대상 계정 {member.email}</p>
      {#if changes.length}
        <dl class="space-y-3 rounded-lg border border-primary-100 bg-primary-50 p-3 text-sm">
          {#each changes as change (change.label)}
            <div><dt class="font-medium">{change.label}</dt><dd class="mt-1 break-words text-slate-700">{change.before} → <strong>{change.after}</strong></dd></div>
          {/each}
        </dl>
      {:else}
        <p class="text-sm text-slate-600">변경된 값이 없습니다.</p>
      {/if}
      <div class="flex justify-end gap-2">
        <Button color="alternative" onclick={backToEdit} disabled={saving}>편집으로 돌아가기</Button>
        <Button onclick={apply} disabled={saving || conflict || !changes.length}>{saving ? '저장 중' : '저장'}</Button>
      </div>
    </section>
  {:else if draft}
    <form class="space-y-4" onsubmit={prepareReview}>
      <h3 bind:this={heading} tabindex="-1" class="font-semibold">구독 및 쿼터 편집</h3>
      <div class="grid grid-cols-2 gap-3">
        <div><Label for="edit-plan" class="mb-1.5">설정 플랜</Label><Select id="edit-plan" items={plans} bind:value={draft.plan} /></div>
        <div><Label for="edit-status" class="mb-1.5">설정 구독 상태</Label><Select id="edit-status" items={statuses} bind:value={draft.status} /></div>
      </div>
      <div><Label for="edit-start" class="mb-1.5">기간 시작</Label><Input id="edit-start" type="datetime-local" bind:value={draft.start} /></div>
      <div><Label for="edit-end" class="mb-1.5">기간 종료</Label><Input id="edit-end" type="datetime-local" bind:value={draft.end} /></div>
      <div class="flex flex-wrap gap-2">
        {#each [30, 90, 365, 0] as days (days)}
          <Button type="button" size="xs" color="alternative" onclick={() => preset(days)}>{days ? `Pro +${days}일` : '종료일 비우기'}</Button>
        {/each}
      </div>
      <Checkbox bind:checked={draft.cancel}>주기 종료 시 해지 예약</Checkbox>
      <div>
        <Label for="edit-quota" class="mb-1.5">저장소 개별 한도</Label>
        <div class="grid grid-cols-[minmax(0,1fr)_6rem] gap-2">
          <input id="edit-quota" type="number" min="0" step="any" placeholder="플랜 기본값" bind:value={draft.quota} class="w-full rounded-lg border border-gray-300 bg-gray-50 px-2.5 text-sm" />
          <Select aria-label="저장소 한도 단위" items={units} bind:value={draft.unit} />
        </div>
      </div>
      <div>
        <Label for="edit-entries" class="mb-1.5">엔트리 개별 한도</Label>
        <input id="edit-entries" type="number" min="1" max="10000000" step="1" placeholder="플랜 기본값" bind:value={draft.entries} class="w-full rounded-lg border border-gray-300 bg-gray-50 p-2.5 text-sm" />
        <p class="mt-2 text-xs text-slate-600">개별 한도를 비우면 서버의 기본 한도가 적용됩니다.</p>
      </div>
      <div><Label for="edit-provider" class="mb-1.5">부여 경로</Label><Input id="edit-provider" bind:value={draft.provider} pattern="[a-z0-9_\-]+" maxlength={32} required /></div>
      <div><Label for="edit-note" class="mb-1.5">관리자 메모</Label><Textarea id="edit-note" bind:value={draft.note} rows={2} maxlength={500} /></div>
      <div class="flex justify-end gap-2">
        <Button type="button" color="alternative" onclick={cancel}>취소</Button>
        <Button type="submit">변경사항 검토</Button>
      </div>
    </form>
  {:else if member.deleting_at}
    <p class="text-sm text-slate-600">삭제 중인 계정은 변경할 수 없습니다.</p>
  {:else if !conflict}
    <button type="button" bind:this={editButton} onclick={edit} class="rounded-lg bg-primary-700 px-5 py-2.5 text-sm font-medium text-white hover:bg-primary-800">구독·쿼터 수정</button>
  {/if}
</div>

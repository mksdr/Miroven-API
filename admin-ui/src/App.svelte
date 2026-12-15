<script lang="ts">
  import { Alert, Button, Input, Label, Spinner } from 'flowbite-svelte';
  import { tick } from 'svelte';
  import { AdminApi, ApiFailure, errorMessage, type Session, type Stats } from './api';
  import { date } from './format';
  import Members from './Members.svelte';
  import Overview from './Overview.svelte';
  import Operations from './Operations.svelte';

  const menus = [
    { key: 'overview', label: '개요' },
    { key: 'users', label: '회원·구독' },
    { key: 'operations', label: '운영 작업' },
  ] as const;
  type Menu = (typeof menus)[number]['key'];
  type View = 'checking' | 'login' | 'forbidden' | 'unavailable' | 'console';

  let view = $state<View>('checking');
  let menu = $state<Menu>('overview');
  let membersOpened = $state(false);
  let session = $state<Session>();
  let stats = $state<Stats>();
  let updatingStats = $state(false);
  let statsError = $state('');
  let authError = $state('');
  let authBusy = $state(false);
  let email = $state('');
  let code = $state('');
  let codeRequested = $state(false);
  let codeInput = $state<HTMLInputElement>();
  let statsRequest: AbortController | undefined;

  const api = new AdminApi((error) => {
    leaveConsole(error.status === 401 ? 'login' : 'forbidden');
    authError = error.status === 401 ? '세션이 만료되었습니다. 다시 로그인하세요.' : '';
  });

  function readMenu() {
    menu = menus.find(({ key }) => `#${key}` === location.hash)?.key ?? 'overview';
    if (menu === 'users') membersOpened = true;
  }

  $effect(() => {
    readMenu();
    void restoreSession();
    return () => statsRequest?.abort();
  });

  function leaveConsole(next: View) {
    statsRequest?.abort();
    updatingStats = false;
    stats = undefined;
    statsError = '';
    membersOpened = false;
    if (next === 'login') {
      api.csrfToken = '';
      session = undefined;
      codeRequested = false;
      code = '';
    }
    view = next;
  }

  async function refreshStats(): Promise<boolean> {
    statsRequest?.abort();
    const request = new AbortController();
    statsRequest = request;
    statsError = '';
    updatingStats = true;
    try {
      const result = await api.stats(request.signal);
      if (request.signal.aborted) return false;
      stats = result;
      return true;
    } catch (error) {
      if (!request.signal.aborted) statsError = errorMessage(error, '운영 정보를 불러오지 못했습니다.');
      return false;
    } finally {
      if (statsRequest === request) updatingStats = false;
    }
  }

  async function enterConsole(nextSession: Session) {
    session = nextSession;
    api.csrfToken = nextSession.csrf_token;
    email = nextSession.email;
    view = 'checking';
    if (await refreshStats()) {
      readMenu();
      view = 'console';
    } else if (view === 'checking') {
      view = 'unavailable';
    }
  }

  async function restoreSession() {
    view = 'checking';
    authError = '';
    statsError = '';
    try {
      await enterConsole(await api.session());
    } catch (error) {
      if (error instanceof ApiFailure && error.status === 401) {
        leaveConsole('login');
      } else {
        authError = '세션을 확인하지 못했습니다.';
        view = 'unavailable';
      }
    }
  }

  async function signIn(event: SubmitEvent) {
    event.preventDefault();
    if (authBusy) return;
    authBusy = true;
    authError = '';
    try {
      if (codeRequested) {
        const verified = await api.verifyCode(email.trim(), code.trim());
        code = '';
        codeRequested = false;
        await enterConsole(verified);
      } else {
        await api.requestCode(email.trim());
        codeRequested = true;
        await tick();
        codeInput?.focus();
      }
    } catch (error) {
      authError = codeRequested && error instanceof ApiFailure && error.status === 401
        ? '인증 코드가 올바르지 않거나 만료되었습니다.'
        : errorMessage(error, codeRequested ? '인증 코드를 확인하지 못했습니다.' : '인증 코드를 보내지 못했습니다.');
    } finally {
      authBusy = false;
    }
  }

  async function logout() {
    if (authBusy) return;
    authBusy = true;
    authError = '';
    try {
      await api.logout();
      leaveConsole('login');
    } catch (error) {
      if (error instanceof ApiFailure && error.status === 401) leaveConsole('login');
      else authError = '로그아웃하지 못했습니다. 다시 시도하세요.';
    } finally {
      authBusy = false;
    }
  }
</script>

<svelte:window onhashchange={readMenu} />

{#if view === 'console'}
  <div class="min-h-screen lg:grid lg:grid-cols-[13rem_minmax(0,1fr)]">
    <aside class="border-b border-slate-200 bg-white px-5 pt-5 lg:min-h-screen lg:border-r lg:border-b-0 lg:pt-7">
      <a href="#overview" class="inline-flex items-center gap-2 text-lg font-semibold tracking-tight text-slate-900">
        <span class="grid size-8 place-items-center rounded-lg bg-primary-700 text-sm text-white" aria-hidden="true">M</span>
        Miroven 관리자
      </a>
      <nav aria-label="관리자 메뉴" class="mt-5 flex gap-1 overflow-x-auto pb-3 lg:mt-9 lg:flex-col">
        {#each menus as item (item.key)}
          <a href={`#${item.key}`} aria-current={menu === item.key ? 'page' : undefined}
            class="rounded-lg px-3 py-2.5 text-sm font-medium whitespace-nowrap {menu === item.key ? 'bg-primary-50 text-primary-800' : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900'}">
            {item.label}
          </a>
        {/each}
      </nav>
    </aside>

    <div class="min-w-0">
      <header class="flex min-h-15 flex-wrap items-center justify-between gap-3 border-b border-slate-200 bg-white px-5 py-2.5 lg:px-8">
        <span class="text-sm text-slate-600">{session?.email}</span>
        <Button color="alternative" size="xs" onclick={logout} disabled={authBusy}>로그아웃</Button>
      </header>
      <main class="mx-auto max-w-[100rem] px-5 py-6 lg:px-8 lg:py-8">
        <div class="mb-5 flex flex-wrap items-center justify-between gap-3">
          <h1 class="text-2xl font-semibold tracking-tight">{menus.find((item) => item.key === menu)?.label}</h1>
          {#if menu !== 'users'}
            <div class="flex flex-wrap items-center gap-3">
              {#if stats}<span class="text-xs text-slate-500">업데이트 {date(stats.generated_at)}</span>{/if}
              <Button color="alternative" size="sm" onclick={refreshStats} disabled={updatingStats}>새로고침</Button>
            </div>
          {/if}
        </div>
        {#if authError}<div class="mb-4" role="alert"><Alert color="red">{authError}</Alert></div>{/if}
        {#if statsError && menu !== 'users'}<div class="mb-4" role="alert"><Alert color="red">{statsError}</Alert></div>{/if}
        {#if menu === 'overview' && stats}
          <Overview {stats} />
        {:else if menu === 'operations' && stats}
          <Operations {api} operations={stats.operations} refresh={refreshStats} refreshing={updatingStats} />
        {/if}
        {#if membersOpened}
          <div hidden={menu !== 'users'}><Members {api} /></div>
        {/if}
      </main>
    </div>
  </div>
{:else}
  <main class="grid min-h-screen place-items-center p-5">
    <section class="w-full max-w-md rounded-2xl border border-slate-200 bg-white p-7 shadow-sm sm:p-9">
      <a href="#overview" class="mb-7 inline-flex items-center gap-2 text-base font-semibold text-slate-900">
        <span class="grid size-8 place-items-center rounded-lg bg-primary-700 text-sm text-white" aria-hidden="true">M</span>
        Miroven 관리자
      </a>
      {#if authError}<div class="mb-4" role="alert"><Alert color="red">{authError}</Alert></div>{/if}
      {#if view === 'checking'}
        <p class="flex items-center gap-3 text-sm text-slate-600" role="status"><Spinner size="4" /> 접속 권한을 확인하는 중입니다.</p>
      {:else if view === 'forbidden'}
        <h1 class="mb-2 text-xl font-semibold">관리자 접근 권한이 없습니다</h1>
        <p class="mb-5 break-all text-sm text-slate-600">{session?.email}</p>
        <Button color="alternative" onclick={logout} disabled={authBusy}>로그아웃</Button>
      {:else if view === 'unavailable'}
        <h1 class="mb-2 text-xl font-semibold">콘솔을 열 수 없습니다</h1>
        {#if statsError}<p class="mb-5 text-sm text-slate-600">{statsError}</p>{/if}
        <Button onclick={restoreSession}>다시 시도</Button>
      {:else}
        <h1 class="mb-4 text-xl font-semibold">관리자 로그인</h1>
        <form class="space-y-4" onsubmit={signIn}>
          {#if codeRequested}
            <p class="break-all text-sm text-slate-600">{email}에 도착한 인증 코드를 입력하세요.</p>
            <div>
              <Label for="login-code" class="mb-1.5">인증 코드</Label>
              <Input id="login-code" type="text" inputmode="numeric" autocomplete="one-time-code" bind:elementRef={codeInput} bind:value={code} required />
            </div>
          {:else}
            <div>
              <Label for="login-email" class="mb-1.5">이메일</Label>
              <Input id="login-email" type="email" autocomplete="email" bind:value={email} required maxlength={320} />
            </div>
          {/if}
          <Button type="submit" class="w-full" disabled={authBusy}>{codeRequested ? '로그인' : '인증 코드 보내기'}</Button>
          {#if codeRequested}
            <Button color="alternative" class="w-full" disabled={authBusy} onclick={() => { codeRequested = false; code = ''; authError = ''; }}>이메일 변경 또는 코드 다시 받기</Button>
          {/if}
        </form>
      {/if}
    </section>
  </main>
{/if}

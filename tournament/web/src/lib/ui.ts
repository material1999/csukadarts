/** Shared by the pages: requests, escaping and the pieces they draw. */

const avatars: Record<string, string> = JSON.parse(
  document.getElementById("avatars")!.textContent!
);

export const $ = <T extends HTMLElement = HTMLElement>(selector: string) =>
  document.querySelector<T>(selector)!;

export const esc = (value: unknown) =>
  String(value ?? "").replace(
    /[&<>"']/g,
    (c) => `&#${c.charCodeAt(0)};`
  );

export const avatar = (id: string, cls = "dt-avatar") =>
  `<img class="${cls}" src="${avatars[id] ?? avatars.default}" alt="">`;

export function toast(message: string) {
  const box = $("#toast");
  box.textContent = message;
  box.hidden = false;
  clearTimeout(Number(box.dataset.timer));
  box.dataset.timer = String(setTimeout(() => (box.hidden = true), 6000));
}

export async function api<T = any>(path: string, method = "GET", body?: unknown): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api${path}`, {
      method,
      headers: body ? { "Content-Type": "application/json" } : {},
      body: body ? JSON.stringify(body) : undefined,
    });
  } catch {
    toast("The app is not running. Start it again.");
    throw new Error("offline");
  }

  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    toast(data.error ?? "Something went wrong.");
    throw new Error(data.error);
  }
  return data;
}

export function hero(title: string, subtitle: string) {
  $(".hero h1").textContent = title;
  $(".hero .subtitle").textContent = subtitle;
}

export function groupTable(table: any[], name: (id: string) => string) {
  const signed = (n: number) => (n > 0 ? `+${n}` : String(n));
  const head = ["#", "Player", "Score", "Played", "Won", "Lost", "Legs Won", "Legs Lost", "Leg Diff"]
    .map((h, i) => `<th class="dt-th" data-align="${i < 2 ? "left" : "center"}">${h}</th>`)
    .join("");

  const rows = table.map((row) => {
    const left = row.active === 0;
    return `
      <tr class="dt-tr ${row["#"] <= 4 ? "qualify" : ""} ${left ? "left-round" : ""}">
        <td class="dt-td" data-muted>#${row["#"]}</td>
        <td class="dt-td"><span class="dt-player">${avatar(row.player_id)}<span>${esc(name(row.player_id))}${left ? " (left)" : ""}</span></span></td>
        <td class="dt-td" data-align="center" data-bold>${row.matches_won}</td>
        <td class="dt-td" data-align="center">${row.matches_played}</td>
        <td class="dt-td" data-align="center">${row.matches_won}</td>
        <td class="dt-td" data-align="center">${row.matches_lost}</td>
        <td class="dt-td" data-align="center">${row.legs_won}</td>
        <td class="dt-td" data-align="center">${row.legs_lost}</td>
        <td class="dt-td" data-align="center">${signed(row.leg_difference)}</td>
      </tr>`;
  });

  return `
    <div class="data-table"><div class="dt-container">
      <table class="dt-table"><thead><tr>${head}</tr></thead>
      <tbody class="dt-tbody">${rows.join("")}</tbody></table>
    </div></div>`;
}

/** The finished round with points and season position, as on the results page. */
export function fullTable(table: any[], name: (id: string) => string) {
  const signed = (n: number) => (n > 0 ? `+${n}` : String(n));
  const percent = (won: number, played: number) => (played ? `${((won / played) * 100).toFixed(2)}%` : "—");
  const stack = (value: unknown, detail = "") =>
    `<span class="dt-stack"><span>${value}</span>${detail ? `<span class="dt-detail">${detail}</span>` : ""}</span>`;
  const cell = (content: unknown, extra = "") => `<td class="dt-td" data-align="center" ${extra}>${content}</td>`;

  const head = ["#", "Player", "Points", "Matches", "Win Rate", "Legs", "Leg Win Rate", "Leg Diff", "Season Pos."]
    .map((h, i) => `<th class="dt-th" data-align="${i < 2 ? "left" : "center"}">${h}</th>`)
    .join("");

  const rows = table.map((row) => {
    const move = row.season_move
      ? `<span class="dt-move ${row.season_move > 0 ? "up" : "down"}">${row.season_move > 0 ? "▲" : "▼"}${Math.abs(row.season_move)}</span>`
      : "";
    return `
      <tr class="dt-tr">
        <td class="dt-td" data-muted>#${row["#"]}</td>
        <td class="dt-td"><span class="dt-player">${avatar(row.player_id)}<span>${esc(name(row.player_id))}</span></span></td>
        ${cell(stack(row.total_points, row.bonus_points ? `${row.bonus_points} bonus` : ""), "data-bold")}
        ${cell(stack(row.matches_played, `${row.matches_won}W · ${row.matches_lost}L`))}
        ${cell(percent(row.matches_won, row.matches_played))}
        ${cell(stack(row.legs_played, `${row.legs_won}W · ${row.legs_lost}L`))}
        ${cell(percent(row.legs_won, row.legs_played))}
        ${cell(signed(row.leg_difference))}
        ${cell(stack(`<span class="dt-rank">#${row.season_position}${move}</span>`, row.season_behind ? `${row.season_behind} pts behind` : ""))}
      </tr>`;
  });

  return `
    <div class="data-table"><div class="dt-container">
      <table class="dt-table"><thead><tr>${head}</tr></thead>
      <tbody class="dt-tbody">${rows.join("")}</tbody></table>
    </div></div>`;
}

export function winnerBanner(id: string, name: (id: string) => string, extra = "") {
  return `<div class="winner">
    ${avatar(id, "winner-avatar")}
    <div><p class="eyebrow">ROUND WINNER</p><h2>${esc(name(id))}</h2></div>
    ${extra}
  </div>`;
}

/** One chip per player; a locked round only lists those who threw a 180. */
export function one80Chips(players: string[], one80s: Record<string, number>, name: (id: string) => string, locked: boolean) {
  const shown = players.filter((p) => !locked || one80s[p]);
  if (!shown.length) return `<p class="empty">No 180s this round.</p>`;
  return shown.map((p) => {
    const count = one80s[p];
    return `<span class="chip ${count ? "has" : ""}">
      <button data-action="180" data-player="${esc(p)}" ${locked ? "disabled" : `title="Add a 180"`}>${avatar(p, "small-avatar")}${esc(name(p))}${count ? `<b>× ${count}</b>` : ""}</button>
      ${count && !locked ? `<button data-action="180-undo" data-player="${esc(p)}" aria-label="Remove one 180 of ${esc(name(p))}">−</button>` : ""}
    </span>`;
  }).join("");
}

export function highestCheckout(value: number | null, holders: string[], name: (id: string) => string) {
  return value
    ? `<strong class="highest">${value}</strong> <span>${esc(holders.map(name).join(", "))}</span>`
    : `<strong class="highest">–</strong>`;
}

/** Semi-final, bronze and final cards, as on the results page. */
export function knockout(matches: any[], name: (id: string) => string) {
  const titles = { semi: "SEMI-FINALS", bronze: "BRONZE MATCH", final: "FINAL" };

  const columns = Object.entries(titles).map(([phase, title]) => {
    const list = matches.filter((m) => m.phase === phase);
    if (!list.length) return "";

    const cards = list.map((m) => {
      const side = (id: string, score: number | null, other: number | null) => `
        <div class="player ${score !== null && score > other! ? "won" : ""}">
          ${avatar(id, "small-avatar")}<span class="name">${esc(name(id))}</span>
          <span class="score">${score ?? "–"}</span>
        </div>`;
      return `<div class="match ${phase === "final" ? "final" : ""}">
        ${side(m.p1, m.s1, m.s2)}${side(m.p2, m.s2, m.s1)}
      </div>`;
    });

    return `<div><p class="eyebrow">${title}</p><div class="stack">${cards.join("")}</div></div>`;
  });

  return `<div class="knockout">${columns.join("")}</div>`;
}

/** One line of a match list. */
export function matchLine(m: any, name: (id: string) => string, tag: string, extra = "") {
  const played = m.s1 !== null && m.s1 !== undefined;
  const side = (id: string, won: boolean, cls: string) =>
    `<span class="side ${cls} ${won ? "won" : ""}">${esc(name(id))}${avatar(id, "small-avatar")}</span>`;

  return `
    <span class="tag">${esc(tag)}</span>
    ${side(m.p1, played && m.s1 > m.s2, "home")}
    <span class="result ${played ? "" : "open"}">${played ? `${m.s1}–${m.s2}` : "vs"}</span>
    ${side(m.p2, played && m.s2 > m.s1, "away")}
    ${extra}`;
}

const SLIDE_MS = 250; // matches the .thumb transition

/**
 * The website's sliding selector (Segmented.astro) for a bar filled in here.
 * Call it after the bar's items are set; `choose` runs when the black
 * background has reached the clicked item.
 */
export function slider(bar: HTMLElement, choose: (item: HTMLElement) => void) {
  const current = bar.querySelector<HTMLElement>(".active");
  if (!current) return;

  const thumb = document.createElement("span");
  thumb.className = "thumb";
  thumb.setAttribute("aria-hidden", "true");
  bar.prepend(thumb);

  const move = (item: HTMLElement) => {
    bar.querySelectorAll(":scope > :not(.thumb)").forEach((other) =>
      other.classList.toggle("active", other === item));
    thumb.style.width = `${item.offsetWidth}px`;
    thumb.style.transform = `translateX(${item.offsetLeft}px)`;
  };

  // segment widths change when the font loads or the window resizes
  const resize = new ResizeObserver(() => move(bar.querySelector<HTMLElement>(".active")!));
  resize.observe(current);
  move(current);
  bar.classList.add("ready");
  bar.scrollLeft = current.offsetLeft - (bar.clientWidth - current.offsetWidth) / 2;

  // coming back with the browser's Back button: show this page's segment
  addEventListener("pageshow", () => move(current));

  bar.onclick = (event) => {
    const item = (event.target as HTMLElement).closest<HTMLElement>(".segmented > :not(.thumb)");
    const modified = event.metaKey || event.ctrlKey || event.shiftKey || event.altKey;
    if (!item || modified || item.classList.contains("active")) return;

    event.preventDefault();
    if (matchMedia("(prefers-reduced-motion: reduce)").matches) return choose(item);

    bar.classList.add("sliding");
    move(item);
    setTimeout(() => {
      bar.classList.remove("sliding");
      choose(item);
    }, SLIDE_MS);
  };
}

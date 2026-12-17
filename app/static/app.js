const state = {
  boards: [],
  meetings: [],
  topics: [],
  aiSettings: null,
  activeMeetingId: null,
};

const elements = {
  board: document.querySelector("#board-filter"),
  year: document.querySelector("#year-filter"),
  query: document.querySelector("#query"),
  includePast: document.querySelector("#include-past"),
  syncButton: document.querySelector("#sync-button"),
  meetingList: document.querySelector("#meeting-list"),
  meetingCount: document.querySelector("#meeting-count"),
  detail: document.querySelector("#meeting-detail"),
  reminder: document.querySelector("#reminder"),
  reminderTitle: document.querySelector("#reminder-title"),
  reminderCopy: document.querySelector("#reminder-copy"),
  dismissReminder: document.querySelector("#dismiss-reminder"),
  notice: document.querySelector("#notice"),
  error: document.querySelector("#error"),
  topicForm: document.querySelector("#topic-form"),
  topicName: document.querySelector("#topic-name"),
  topicQuery: document.querySelector("#topic-query"),
  topics: document.querySelector("#topics"),
  aiSettingsForm: document.querySelector("#ai-settings-form"),
  aiProvider: document.querySelector("#ai-provider"),
  copilotModel: document.querySelector("#copilot-model"),
  ollamaModel: document.querySelector("#ollama-model"),
  ollamaModelOptions: document.querySelector("#ollama-model-options"),
  copilotModelField: document.querySelector("#copilot-model-field"),
  ollamaModelField: document.querySelector("#ollama-model-field"),
  aiSettingsStatus: document.querySelector("#ai-settings-status"),
  template: document.querySelector("#meeting-card-template"),
};

const dateFormatter = new Intl.DateTimeFormat("nb-NO", {
  weekday: "short",
  day: "numeric",
  month: "long",
  year: "numeric",
  timeZone: "Europe/Oslo",
});
const monthFormatter = new Intl.DateTimeFormat("nb-NO", {
  month: "short",
  timeZone: "Europe/Oslo",
});
const timeFormatter = new Intl.DateTimeFormat("nb-NO", {
  hour: "2-digit",
  minute: "2-digit",
  hour12: false,
  timeZone: "Europe/Oslo",
});

async function request(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: {
      "Content-Type": "application/json",
      ...(options.headers || {}),
    },
  });
  if (!response.ok) {
    let detail = `Forespørselen feilet (${response.status})`;
    try {
      const body = await response.json();
      if (body.detail) detail = body.detail;
    } catch {
      // The status code is still a useful error for non-JSON responses.
    }
    const error = new Error(detail);
    error.status = response.status;
    throw error;
  }
  return response.json();
}

function showError(error) {
  elements.error.textContent = error instanceof Error ? error.message : String(error);
  elements.error.hidden = false;
}

function clearMessages() {
  elements.error.hidden = true;
  elements.notice.hidden = true;
}

function showNotice(message) {
  elements.notice.textContent = message;
  elements.notice.hidden = false;
}

function formatMeetingTime(value) {
  return timeFormatter.format(new Date(value));
}

function formatMeetingDate(value) {
  return dateFormatter.format(new Date(value));
}

function getActiveAIName() {
  if (!state.aiSettings) return "den valgte AI-leverandøren";
  if (state.aiSettings.provider === "copilot") {
    return `GitHub Copilot${state.aiSettings.copilot_model ? ` (${state.aiSettings.copilot_model})` : " (kontoens standardmodell)"}`;
  }
  return `Ollama (${state.aiSettings.ollama_model})`;
}

async function loadLocalData() {
  clearMessages();
  const params = new URLSearchParams();
  if (elements.board.value) params.set("board_id", elements.board.value);
  if (elements.query.value.trim()) params.set("q", elements.query.value.trim());
  if (elements.includePast.checked) params.set("include_past", "true");

  const [boards, meetings, reminders, topics, aiSettings] = await Promise.all([
    request("api/boards"),
    request(`api/meetings?${params}`),
    request("api/reminders"),
    request("api/topics"),
    request("api/settings/ai"),
  ]);
  state.boards = boards;
  state.meetings = meetings.filter(
    (meeting) =>
      new Date(meeting.start_at).getFullYear() === Number(elements.year.value),
  );
  state.topics = topics;
  state.aiSettings = aiSettings;
  renderBoards();
  renderMeetings();
  renderReminder(reminders);
  renderTopics();
  renderAISettings();
}

function renderBoards() {
  const current = elements.board.value;
  elements.board.replaceChildren(new Option("Alle utvalg", ""));
  for (const board of state.boards) {
    elements.board.append(new Option(board.name, String(board.id)));
  }
  if ([...elements.board.options].some((option) => option.value === current)) {
    elements.board.value = current;
  }
}

function renderMeetings() {
  elements.meetingList.replaceChildren();
  elements.meetingCount.textContent = String(state.meetings.length);
  if (state.meetings.length === 0) {
    const empty = document.createElement("div");
    empty.className = "empty-state";
    empty.style.minHeight = "250px";
    empty.innerHTML =
      "<div class='empty-icon'>?</div><h3>Ingen lokale møter ennå</h3><p>Portaldata hentes først når du velger «Oppdater møter».</p>";
    elements.meetingList.append(empty);
    return;
  }
  for (const meeting of state.meetings) {
    const card = elements.template.content.firstElementChild.cloneNode(true);
    card.classList.toggle("active", meeting.id === state.activeMeetingId);
    const date = new Date(meeting.start_at);
    card.querySelector(".date-day").textContent = String(date.getDate());
    card.querySelector(".date-month").textContent = monthFormatter.format(date);
    card.querySelector(".meeting-name").textContent = meeting.board_name;
    card.querySelector(".meeting-time").textContent =
      `${formatMeetingTime(meeting.start_at)}${meeting.room ? ` · ${meeting.room}` : ""}`;
    card.querySelector(".meeting-cases").textContent =
      `${meeting.case_count} saker${date.getTime() < Date.now() ? " · avholdt" : ""}`;
    card.addEventListener("click", () => {
      state.activeMeetingId = meeting.id;
      renderMeetings();
      void loadMeeting(meeting.id);
    });
    elements.meetingList.append(card);
  }
}

function renderReminder(reminders) {
  if (reminders.length === 0) {
    elements.reminder.hidden = true;
    return;
  }
  elements.reminderTitle.textContent =
    reminders.length === 1
      ? "Et møte starter innen sju dager"
      : `${reminders.length} møter starter innen sju dager`;
  elements.reminderCopy.textContent = reminders
    .slice(0, 2)
    .map(
      (meeting) =>
        `${meeting.board_name} ${formatMeetingDate(meeting.start_at)}`,
    )
    .join(" · ");
  elements.reminder.hidden = false;
}

async function loadMeeting(meetingId) {
  elements.detail.className = "empty-state";
  elements.detail.innerHTML = "<p>Laster møtet…</p>";
  try {
    const meeting = await request(`api/meetings/${meetingId}`);
    elements.detail.className = "";
    elements.detail.replaceChildren();

    const header = document.createElement("div");
    header.className = "detail-hero";
    const eyebrow = create("p", "eyebrow", meeting.board_name);
    const title = create("h2", "", formatMeetingDate(meeting.start_at));
    const meta = create(
      "div",
      "detail-meta",
      `${formatMeetingTime(meeting.start_at)}${meeting.end_at ? `–${formatMeetingTime(meeting.end_at)}` : ""}` +
        (meeting.place || meeting.room
          ? ` · ${[meeting.place, meeting.room].filter(Boolean).join(", ")}`
          : ""),
    );
    const source = document.createElement("a");
    source.className = "source-link";
    source.href = meeting.source_url;
    source.target = "_blank";
    source.rel = "noreferrer";
    source.textContent = "Åpne originalmøte i Elements ↗";
    header.append(eyebrow, title, meta, source);

    const analysisBox = document.createElement("div");
    analysisBox.className = "analysis-box";
    const analysisCopy = document.createElement("div");
    const agendaIsPublished = meeting.cases.length > 0;
    analysisCopy.append(
      create("strong", "", "Forbered med AI"),
      create(
        "p",
        "",
        agendaIsPublished
          ? `Dokumenter hentes og analyseres først nå med ${getActiveAIName()}.`
          : "Sakslisten er ikke publisert ennå. Oppdater møtet igjen etter at innkallingen er tilgjengelig.",
      ),
    );
    const analyzeButton = create("button", "button secondary", "Analyser møte");
    analyzeButton.type = "button";
    analyzeButton.disabled = !agendaIsPublished;
    if (!agendaIsPublished) {
      analyzeButton.title = "Ingen offentlige saker er publisert ennå";
      analyzeButton.textContent = "Venter på innkalling";
    }
    analyzeButton.addEventListener("click", () =>
      analyzeMeeting(meetingId, analyzeButton),
    );
    analysisBox.append(analysisCopy, analyzeButton);

    const summaryTarget = create("div", "", "");
    summaryTarget.id = "summary-target";

    const caseHeading = document.createElement("div");
    caseHeading.className = "case-section-heading";
    caseHeading.append(
      create("h3", "", "Saksoversikt"),
      create("span", "count", String(meeting.cases.length)),
    );

    const cases = document.createElement("div");
    cases.className = "case-list";
    for (const item of meeting.cases) {
      const card = document.createElement("article");
      card.className = "case-card";
      card.append(
        create("div", "case-number", item.case_number || "Sak"),
        create("h4", "", item.title),
        create(
          "span",
          "badge",
          item.protocol_published ? "Vedtak publisert" : "Under behandling",
        ),
      );
      cases.append(card);
    }

    const agentBox = document.createElement("div");
    agentBox.className = "agent-box";
    agentBox.append(
      create("strong", "", "Spør om møtet"),
      create("p", "", "Agenten bruker valgt AI-leverandør, men svarer bare fra lagret sammendrag og dokumentkilder."),
    );
    const agentForm = document.createElement("form");
    agentForm.className = "agent-form";
    const agentInput = document.createElement("input");
    agentInput.required = true;
    agentInput.placeholder = "Hva bør jeg merke meg?";
    const agentButton = create("button", "button secondary", "Spør");
    agentButton.type = "submit";
    const agentAnswer = create("div", "agent-answer", "");
    agentAnswer.hidden = true;
    agentForm.append(agentInput, agentButton);
    agentForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      agentButton.disabled = true;
      try {
        const response = await request("api/agent", {
          method: "POST",
          body: JSON.stringify({
            meeting_id: meetingId,
            question: agentInput.value,
          }),
        });
        agentAnswer.replaceChildren(
          create("span", "ai-label", `AI-generert · ${response.model}`),
          document.createElement("br"),
          document.createTextNode(response.answer),
        );
        agentAnswer.hidden = false;
      } catch (cause) {
        showError(cause);
      } finally {
        agentButton.disabled = false;
      }
    });
    agentBox.append(agentForm, agentAnswer);

    const changeBox = document.createElement("div");
    changeBox.className = "summary-box";
    changeBox.hidden = meeting.changes.length === 0;
    changeBox.append(
      create("h3", "", "Endringer siden forrige oppdatering"),
    );
    const changeList = document.createElement("ul");
    for (const change of meeting.changes) {
      const label =
        change.entity_type === "meeting"
          ? "Møteinformasjon"
          : `${change.case_number || "Sak"}${change.title ? `: ${change.title}` : ""}`;
      changeList.append(
        create(
          "li",
          "",
          `${label} · ${change.field_name === "removed_from_meeting" ? "fjernet fra saksliste" : "oppdatert"}`,
        ),
      );
    }
    changeBox.append(changeList);

    elements.detail.append(
      header,
      analysisBox,
      summaryTarget,
      changeBox,
      caseHeading,
      cases,
      agentBox,
    );
    if (meeting.summary) {
      renderSummary({
        meeting_id: meetingId,
        ...meeting.summary,
      });
    }
  } catch (cause) {
    showError(cause);
    elements.detail.className = "empty-state";
    elements.detail.textContent = "Møtet kunne ikke lastes.";
  }
}

async function analyzeMeeting(meetingId, button) {
  clearMessages();
  button.disabled = true;
  button.textContent = "Analyserer…";
  try {
    const result = await request(`api/meetings/${meetingId}/analyze`, {
      method: "POST",
      body: "{}",
    });
    renderSummary(result);
    showNotice("Sammendraget er generert lokalt og er merket som AI-generert.");
  } catch (cause) {
    showError(cause);
  } finally {
    button.disabled = false;
    button.textContent = "Analyser møte";
  }
}

function renderSummary(result) {
  const target = document.querySelector("#summary-target");
  if (!target) return;
  const { summary } = result;
  target.className = "summary-box";
  target.replaceChildren(
    create("span", "ai-label", `AI-generert · ${result.model}`),
  );
  const overview = document.createElement("ul");
  for (const point of summary.overview) overview.append(create("li", "", point));
  target.append(create("h3", "", "Kort oversikt"), overview);
  if (summary.priority_cases.length) {
    const priorities = document.createElement("ul");
    for (const point of summary.priority_cases) priorities.append(create("li", "", point));
    target.append(create("h4", "", "Særlig viktig"), priorities);
  }
  for (const item of summary.cases) {
    const card = document.createElement("article");
    card.className = "summary-case";
    card.append(
      create("h4", "", `${item.case_number || "Sak"} · ${item.title}`),
      create("p", "", item.summary),
    );
    if (item.proposed_decision) {
      card.append(create("p", "", `Vedtak/forslag: ${item.proposed_decision}`));
    }
    if (item.economic_consequences) {
      card.append(create("p", "", `Økonomi: ${item.economic_consequences}`));
    }
    if (item.change_since_previous) {
      card.append(create("p", "", `Endring: ${item.change_since_previous}`));
    }
    const citations = create("div", "citations", "");
    for (const citation of item.citations) {
      const link = document.createElement("a");
      link.href = citation.url;
      link.target = "_blank";
      link.rel = "noreferrer";
      link.textContent =
        `${citation.title}${citation.page ? `, side ${citation.page}` : ""} ↗`;
      citations.append(link);
    }
    card.append(citations);
    target.append(card);
  }
}

function renderTopics() {
  elements.topics.replaceChildren();
  for (const topic of state.topics) {
    const tag = create(
      "button",
      "badge",
      `${topic.name}: ${topic.query}${topic.board_name ? ` · ${topic.board_name}` : ""}`,
    );
    tag.type = "button";
    tag.title = "Filtrer på tema";
    tag.addEventListener("click", () => {
      elements.query.value = topic.query;
      void loadLocalData().catch(showError);
    });
    elements.topics.append(tag);
  }
}

function renderAISettings() {
  if (!state.aiSettings) return;
  elements.aiProvider.value = state.aiSettings.provider;
  elements.copilotModel.value = state.aiSettings.copilot_model || "";
  elements.ollamaModel.value = state.aiSettings.ollama_model;
  elements.ollamaModelOptions.replaceChildren(
    ...(state.aiSettings.available_ollama_models || []).map((model) =>
      new Option(model, model),
    ),
  );
  updateAIModelFields();
  if (state.aiSettings.provider === "copilot") {
    elements.aiSettingsStatus.textContent =
      `Aktiv: GitHub Copilot · ${state.aiSettings.copilot_model || "kontoens standardmodell"}`;
  } else if (!state.aiSettings.ollama_available) {
    elements.aiSettingsStatus.textContent =
      "Ollama er ikke tilgjengelig på den konfigurerte adressen.";
  } else {
    const models = state.aiSettings.available_ollama_models || [];
    const installed = models.includes(state.aiSettings.ollama_model);
    elements.aiSettingsStatus.textContent = installed
      ? `Aktiv: Ollama · ${state.aiSettings.ollama_model}`
      : `Modellen «${state.aiSettings.ollama_model}» er ikke installert i Ollama.`;
  }
}

function updateAIModelFields() {
  const ollama = elements.aiProvider.value === "ollama";
  elements.copilotModelField.hidden = ollama;
  elements.ollamaModelField.hidden = !ollama;
  elements.copilotModel.required = false;
  elements.ollamaModel.required = ollama;
}

function create(tag, className, text) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  element.textContent = text;
  return element;
}

elements.syncButton.addEventListener("click", async () => {
  clearMessages();
  elements.syncButton.disabled = true;
  elements.syncButton.textContent = "Oppdaterer…";
  try {
    const boardIds = elements.board.value
      ? [Number(elements.board.value)]
      : state.boards.length
        ? state.boards
            .filter((board) =>
              ["Formannskapet", "Kommunestyret"].includes(board.name),
            )
            .map((board) => board.id)
        : [8, 9];
    const result = await request("api/sync", {
      method: "POST",
      body: JSON.stringify({
        year: Number(elements.year.value),
        board_ids: boardIds,
      }),
    });
    await loadLocalData();
    showNotice(
      `Oppdatert: ${result.imported} nye møter, ${result.updated} oppdaterte og ${result.skipped} ikke hentet.`,
    );
  } catch (cause) {
    showError(cause);
  } finally {
    elements.syncButton.disabled = false;
    elements.syncButton.innerHTML =
      '<span class="button-icon" aria-hidden="true">↻</span> Oppdater møter';
  }
});

elements.dismissReminder.addEventListener("click", () => {
  elements.reminder.hidden = true;
});

elements.aiProvider.addEventListener("change", updateAIModelFields);

elements.aiSettingsForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  clearMessages();
  const submitButton = elements.aiSettingsForm.querySelector('button[type="submit"]');
  submitButton.disabled = true;
  try {
    const saved = await request("api/settings/ai", {
      method: "PATCH",
      body: JSON.stringify({
        provider: elements.aiProvider.value,
        copilot_model: elements.copilotModel.value,
        ollama_model: elements.ollamaModel.value,
      }),
    });
    state.aiSettings = saved;
    renderAISettings();
    showNotice("AI-agent og modell er lagret.");
  } catch (cause) {
    showError(cause);
  } finally {
    submitButton.disabled = false;
  }
});

elements.topicForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  clearMessages();
  try {
    await request("api/topics", {
      method: "POST",
      body: JSON.stringify({
        name: elements.topicName.value,
        query: elements.topicQuery.value,
        board_id: elements.board.value ? Number(elements.board.value) : null,
      }),
    });
    elements.topicForm.reset();
    await loadLocalData();
    showNotice("Temaet er lagret lokalt.");
  } catch (cause) {
    showError(cause);
  }
});

let searchTimer;
elements.query.addEventListener("input", () => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => void loadLocalData().catch(showError), 250);
});
elements.board.addEventListener("change", () => void loadLocalData().catch(showError));
elements.year.addEventListener("change", () => renderMeetings());
elements.includePast.addEventListener("change", () => void loadLocalData().catch(showError));

loadLocalData().catch(showError);


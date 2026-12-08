const stages = [
  ["todo", "To do"], ["progress", "In progress"], ["qa", "QA"], ["released", "Released"],
];
const get = (id) => document.getElementById(id);
const board = get("board");
const tabs = get("stages");
const apply = get("apply");
const create = get("create");
const team = get("team");
const retry = get("retry");
const notice = get("notice");
const signInPanel = get("sign-in");
const signInForm = get("sign-in-form");
const signInError = get("sign-in-error");
const signOutButton = get("sign-out");
const taskDialog = get("task-dialog");
const taskForm = get("task-form");
const teamDialog = get("team-dialog");
const teamForm = get("team-form");
const draftButton = get("generate-draft");
const draftStatus = get("draft-status");
const review = get("plan-review");
const summary = get("plan-summary");
const useSummary = get("use-summary");
const steps = get("plan-steps");
const addStep = get("add-step");
const stageTask = taskForm.querySelector('[type="submit"]');
const problem = taskForm.elements.description;
const taskTitle = taskForm.elements.title;
const collapsedCards = new Set();

let draft;
let actor;
let authenticated = false;
let draftSubmit;
let boardSubmit;
let savedContent;
let busy = false;
let dragId;
let editingId;
let parentId;
let draftRequest;
let activeStage = stages.some(([key]) => key === location.hash.slice(1))
  ? location.hash.slice(1) : "todo";

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function options(select, items, value) {
  select.replaceChildren(...items.map(([id, label]) => new Option(label, id)));
  select.value = value;
}

function statusMessage(text, error = false) {
  notice.textContent = text;
  notice.classList.toggle("error", error);
}

function content() {
  return JSON.stringify([draft.members, draft.tasks]);
}

function dirty() {
  return draft && content() !== savedContent;
}

function canEdit() {
  return authenticated && (actor.role === "editor" || actor.role === "admin");
}

function controls() {
  apply.disabled = busy || !canEdit() || !dirty();
  create.disabled = team.disabled = busy || !canEdit() || !draft;
  signOutButton.disabled = busy;
  apply.textContent = busy && draft ? "Applying..." : "Apply changes";
}

function selectStage(status) {
  activeStage = status;
  history.replaceState(null, "", "#" + status);
}

function stageChange() {
  render();
  statusMessage(dirty() ? "Changes ready to apply." : "All changes saved.");
}

function moveTask(task, status, restoreFocus = false) {
  if (busy || !canEdit() || task.status === status) return;
  task.status = status;
  selectStage(status);
  stageChange();
  if (restoreFocus) document.getElementById("status-" + task.id)?.focus();
}

function dropTarget(target, status) {
  target.addEventListener("dragover", (event) => {
    const task = draft.tasks.find((item) => item.id === dragId);
    if (!task || task.status === status) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = "move";
    target.classList.add("drop");
  });
  target.addEventListener("dragleave", (event) => {
    if (!target.contains(event.relatedTarget)) target.classList.remove("drop");
  });
  target.addEventListener("drop", (event) => {
    if (!dragId) return;
    event.preventDefault();
    const task = draft.tasks.find((item) => item.id === dragId);
    endDrag();
    if (task) moveTask(task, status);
  });
}

function endDrag() {
  dragId = undefined;
  document.querySelectorAll(".dragging, .drop").forEach((node) =>
    node.classList.remove("dragging", "drop"));
}

function touchHandle(task, card) {
  const handle = element("span", "touch-grip", "Drag");
  handle.setAttribute("aria-hidden", "true");
  let destination;
  handle.addEventListener("pointerdown", (event) => {
    handle.setPointerCapture(event.pointerId);
    card.classList.add("dragging");
  });
  handle.addEventListener("pointermove", (event) => {
    if (!handle.hasPointerCapture(event.pointerId)) return;
    destination?.classList.remove("drop");
    destination = document.elementFromPoint(event.clientX, event.clientY)?.closest("[data-stage]");
    if (destination?.dataset.stage !== task.status) destination?.classList.add("drop");
  });
  handle.addEventListener("pointerup", () => {
    const status = destination?.dataset.stage;
    if (status) moveTask(task, status);
  });
  handle.addEventListener("lostpointercapture", () => {
    destination = undefined;
    endDrag();
  });
  return handle;
}

function removeTask(task) {
  if (!canEdit()) return;
  const children = draft.tasks.filter((item) => item.parent_id === task.id);
  const message = children.length ? "Remove this task and all its subtasks?" : "Remove this " + (task.parent_id ? "subtask?" : "task?");
  if (!confirm(message)) return;
  draft.tasks = draft.tasks.filter((item) => item.id !== task.id && item.parent_id !== task.id);
  stageChange();
  if (task.parent_id) get("details-" + task.parent_id)?.querySelector("summary").focus();
  else create.focus();
}

function removeButton(task) {
  const button = element("button", "remove-task", "Remove");
  button.type = "button";
  button.disabled = busy || !canEdit();
  button.setAttribute("aria-label", "Remove " + task.title);
  button.addEventListener("click", () => removeTask(task));
  return button;
}

function taskDates(container, task) {
  for (const [label, date] of [["Issued", task.issue_date], ["Due", task.due_date]]) {
    if (!date) continue;
    const row = element("p", "meta", label + " ");
    const time = element("time", "", date);
    time.dateTime = date;
    row.append(time);
    container.append(row);
  }
}

function checklistItem(task, memberNames) {
  const row = element("li", "checklist-item");
  const check = element("input");
  check.id = "check-" + task.id;
  check.type = "checkbox";
  check.disabled = busy || !canEdit();
  check.checked = task.status === "released";
  check.addEventListener("change", () => {
    task.status = check.checked ? "released" : "todo";
    stageChange();
    get(check.id)?.focus();
  });
  const label = element("label", "check checklist-label");
  label.append(check, element("span", "", task.title));
  row.append(label, element("p", "meta", "Assigned to " + (memberNames.get(task.assignee_id) || "no one")));
  taskDates(row, task);
  if (task.description) row.append(element("p", "meta task-description", task.description));
  const edit = element("button", "", "Edit");
  edit.type = "button";
  edit.disabled = busy || !canEdit();
  edit.setAttribute("aria-label", "Edit " + task.title);
  edit.addEventListener("click", () => openTask(task));
  const controls = element("div", "card-controls");
  controls.append(edit, removeButton(task));
  row.append(controls);
  return row;
}

function taskCard(task, memberNames, subtasks) {
  const card = element("article", "card");
  card.draggable = !busy && canEdit();
  card.addEventListener("dragstart", (event) => {
    if (event.target !== card) return;
    dragId = task.id;
    event.dataTransfer.setData("text/plain", task.id);
    event.dataTransfer.effectAllowed = "move";
    card.classList.add("dragging");
  });
  card.addEventListener("dragend", endDrag);

  const title = element("button", "task-title", task.title);
  title.disabled = busy || !canEdit();
  title.addEventListener("click", () => openTask(task));
  const person = memberNames.get(task.assignee_id) || "no one";
  card.append(title, element("p", "meta", "Assigned to " + person));
  taskDates(card, task);

  const actions = element("div", "card-controls");
  const status = element("select");
  status.id = "status-" + task.id;
  status.disabled = busy || !canEdit();
  status.setAttribute("aria-label", "Status for " + task.title);
  options(status, stages, task.status);
  status.addEventListener("change", () => moveTask(task, status.value, true));
  actions.append(status);
  const add = element("button", "", "+ Subtask");
  add.disabled = busy || !canEdit();
  add.addEventListener("click", () => openTask(null, task));
  actions.append(add, removeButton(task));
  if (!busy && canEdit()) actions.append(touchHandle(task, card));
  card.append(actions);

  const details = element("details", "task-details");
  details.id = "details-" + task.id;
  details.open = !collapsedCards.has(task.id);
  details.addEventListener("toggle", () => {
    if (!details.isConnected) return;
    if (details.open) collapsedCards.delete(task.id);
    else collapsedCards.add(task.id);
  });
  const count = subtasks.filter((item) => item.status === "released").length;
  const detailLabel = subtasks.length ? "Details and subtasks (" + count + "/" + subtasks.length + ")" : "Details";
  details.append(element("summary", "", detailLabel));
  if (task.description) details.append(element("p", "task-description", task.description));
  if (subtasks.length) {
    const checklist = element("ul", "checklist");
    checklist.append(...subtasks.map((item) => checklistItem(item, memberNames)));
    details.append(checklist);
  } else if (!task.description) {
    details.append(element("p", "muted", "No description or subtasks yet."));
  }
  card.append(details);
  return card;
}

function render() {
  controls();
  board.replaceChildren();
  tabs.replaceChildren();
  const memberNames = new Map(draft.members.map(({ id, name }) => [id, name]));
  const subtasksByParent = new Map();
  for (const task of draft.tasks) {
    if (!task.parent_id) continue;
    if (!subtasksByParent.has(task.parent_id)) subtasksByParent.set(task.parent_id, []);
    subtasksByParent.get(task.parent_id).push(task);
  }
  for (const [status, label] of stages) {
    const tasks = draft.tasks.filter((task) => !task.parent_id && task.status === status);
    const tab = element("button", "", label);
    tab.dataset.stage = status;
    tab.setAttribute("aria-controls", "lane-" + status);
    tab.setAttribute("aria-current", String(activeStage === status));
    tab.addEventListener("click", () => {
      selectStage(status);
      render();
      tabs.children[stages.findIndex(([key]) => key === status)].focus();
    });
    dropTarget(tab, status);
    tabs.append(tab);

    const lane = element("section", "lane");
    lane.dataset.stage = status;
    lane.id = "lane-" + status;
    lane.classList.toggle("active", activeStage === status);
    const heading = element("h2", "", label);
    heading.append(element("span", "count", String(tasks.length)));
    lane.append(heading);
    dropTarget(lane, status);
    if (tasks.length) {
      lane.append(...tasks.map((task) => taskCard(task, memberNames, subtasksByParent.get(task.id) || [])));
    } else {
      lane.append(element("p", "empty", "No tasks in this stage."));
    }
    board.append(lane);
  }
}

function openTask(task, parent) {
  if (!canEdit()) return;
  editingId = task?.id;
  parentId = task?.parent_id || parent?.id || null;
  const parentTask = parentId && draft.tasks.find((item) => item.id === parentId);
  get("task-heading").textContent = task ? "Edit task" : parent ? "New subtask" : "New task";
  const parentLabel = get("parent-label");
  parentLabel.hidden = !parentTask;
  parentLabel.textContent = parentTask ? "Parent task: " + parentTask.title : "";
  const fields = taskForm.elements;
  taskForm.reset();
  resetPlan();
  get("draft-actions").hidden = Boolean(parentId);
  fields.title.value = task?.title || "";
  fields.description.value = task?.description || "";
  fields.issue_date.value = task ? task.issue_date || "" : new Date().toLocaleDateString("sv-SE");
  fields.due_date.value = task?.due_date || "";
  options(fields.assignee_id, [["", "Unassigned"], ...draft.members.map(({ id, name }) =>
    [id, name])], task?.assignee_id ?? parent?.assignee_id ?? "");
  options(fields.status, stages, task?.status || (parentId ? "todo" : activeStage));
  taskDialog.showModal();
}

function cancelDraft() {
  draftRequest?.abort();
  draftRequest = undefined;
  draftButton.disabled = false;
  draftButton.textContent = "Draft from title";
}

function resetPlan() {
  draftSubmit = undefined;
  cancelDraft();
  draftStatus.textContent = "";
  review.hidden = true;
  summary.value = "";
  useSummary.checked = false;
  steps.replaceChildren();
  updatePlanControls();
}

function updatePlanControls() {
  addStep.disabled = steps.children.length >= 10;
  stageTask.textContent = [...steps.querySelectorAll("input")].some((input) => input.value.trim())
    ? "Stage task and subtasks" : "Stage task";
}

function addPlanStep({ title = "", description = "" } = {}) {
  const row = element("li", "plan-step");
  const titleLabel = element("label", "", "Subtask title");
  const titleInput = element("input");
  titleInput.maxLength = 160;
  titleInput.value = title;
  titleInput.addEventListener("input", () => {
    titleInput.setCustomValidity("");
    updatePlanControls();
  });
  const descriptionLabel = element("label", "", "Subtask description");
  const descriptionInput = element("textarea");
  descriptionInput.rows = 2;
  descriptionInput.maxLength = 4000;
  descriptionInput.value = description;
  descriptionInput.addEventListener("input", () => titleInput.setCustomValidity(""));
  const remove = element("button", "", "Remove subtask");
  remove.type = "button";
  remove.addEventListener("click", () => {
    row.remove();
    updatePlanControls();
    addStep.focus();
  });
  titleLabel.append(titleInput);
  descriptionLabel.append(descriptionInput);
  row.append(titleLabel, descriptionLabel, remove);
  steps.append(row);
  updatePlanControls();
  return titleInput;
}

function showManualPlan() {
  review.hidden = false;
  if (!steps.children.length) return addPlanStep();
  return steps.querySelector("input");
}

get("manual-plan").addEventListener("click", () => {
  cancelDraft();
  draftStatus.textContent = "";
  showManualPlan().focus();
});
addStep.addEventListener("click", () => addPlanStep().focus());
for (const field of [taskTitle, problem]) {
  field.addEventListener("input", () => {
    if (draftRequest) cancelDraft();
    if (field === problem) useSummary.checked = false;
    draftStatus.textContent = review.hidden ? "" : "The task changed. Check that your plan still matches.";
  });
}
taskDialog.addEventListener("close", cancelDraft);

draftButton.addEventListener("click", async () => {
  const title = taskTitle.value.trim();
  const description = problem.value.trim();
  if (!title) {
    draftStatus.textContent = "Enter a task title to draft a description and subtasks.";
    taskTitle.focus();
    return;
  }
  const prompt = "Title: " + title + (description ? "\nDescription: " + description : "");
  const body = JSON.stringify({ problem: prompt });
  draftSubmit = submitKey(draftSubmit, body);
  const controller = new AbortController();
  draftRequest = controller;
  draftButton.disabled = true;
  draftButton.textContent = "Drafting...";
  draftStatus.textContent = "Drafting a summary and subtasks...";
  try {
    const plan = await request({
      method: "POST",
      headers: { "Content-Type": "application/json", "Idempotency-Key": draftSubmit.key },
      body,
      signal: controller.signal,
    }, "/api/drafts");
    if (draftRequest !== controller || !taskDialog.open) return;
    steps.replaceChildren();
    summary.value = plan.summary;
    useSummary.checked = !description;
    if (!description) problem.value = plan.summary;
    plan.subtasks.forEach(addPlanStep);
    review.hidden = false;
    draftStatus.textContent = "Review and edit the summary and subtasks below.";
  } catch (error) {
    if (draftRequest !== controller || !taskDialog.open) return;
    draftStatus.textContent = error.message + " You can plan subtasks manually below.";
    showManualPlan();
  } finally {
    if (draftRequest === controller) cancelDraft();
  }
});

taskForm.addEventListener("submit", (event) => {
  event.preventDefault();
  if (!canEdit()) return;
  const fields = taskForm.elements;
  const title = fields.title.value.trim();
  if (!title) {
    fields.title.setCustomValidity("Enter a title.");
    fields.title.reportValidity();
    return;
  }
  const subtasks = [];
  for (const row of steps.children) {
    const input = row.querySelector("input");
    const stepTitle = input.value.trim();
    const stepDescription = row.querySelector("textarea").value.trim();
    if (!stepTitle && stepDescription) {
      input.setCustomValidity("Enter a title for this subtask.");
      input.reportValidity();
      return;
    }
    if (stepTitle) subtasks.push({ title: stepTitle, description: stepDescription });
  }
  const task = {
    id: editingId || crypto.randomUUID(),
    title,
    description: useSummary.checked && summary.value.trim() ? summary.value.trim() : problem.value.trim(),
    status: fields.status.value,
    assignee_id: fields.assignee_id.value || null,
    parent_id: parentId,
    issue_date: fields.issue_date.value || null,
    due_date: fields.due_date.value || null,
  };
  const existing = draft.tasks.findIndex((item) => item.id === editingId);
  if (existing >= 0) draft.tasks[existing] = task;
  else draft.tasks.push(task);
  draft.tasks.push(...subtasks.map((step) => ({
    ...step, id: crypto.randomUUID(), status: "todo", assignee_id: task.assignee_id, parent_id: task.id,
    issue_date: task.issue_date, due_date: null,
  })));
  taskDialog.close();
  const parent = draft.tasks.find((item) => item.id === task.parent_id);
  const card = parent || task;
  if (parent || subtasks.length) collapsedCards.delete(card.id);
  selectStage(card.status);
  stageChange();
  if (parent) get("check-" + task.id)?.focus();
  else get("status-" + task.id)?.closest(".card")?.querySelector(".task-title").focus();
});

function listMembers() {
  get("members").replaceChildren(...draft.members.map(({ name }) => element("li", "", name)));
  get("members").hidden = !draft.members.length;
}

teamForm.addEventListener("submit", (event) => {
  event.preventDefault();
  if (!canEdit()) return;
  const input = teamForm.elements.name;
  const name = input.value.trim();
  if (!name) {
    input.setCustomValidity("Enter a member name.");
    input.reportValidity();
    return;
  }
  draft.members.push({ id: crypto.randomUUID(), name });
  teamForm.reset();
  listMembers();
  stageChange();
  input.focus();
});

for (const input of [taskForm.elements.title, teamForm.elements.name]) {
  input.addEventListener("input", () => input.setCustomValidity(""));
}
for (const dialog of [taskDialog, teamDialog]) {
  dialog.querySelector("[data-close]").addEventListener("click", () => dialog.close());
  dialog.addEventListener("close", () => {
    dialog.querySelector("input").setCustomValidity("");
  });
}

function submitKey(previous, body) {
  return previous?.body === body ? previous : { body, key: crypto.randomUUID() };
}

async function request(config, path = "/api/board") {
  const response = await fetch(path, { cache: "no-store", ...config });
  if (response.status === 204) return null;
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = Array.isArray(payload.detail)
      ? payload.detail.map(({ msg }) => msg).join(" ") : payload.detail;
    if (response.status === 401 && !path.startsWith("/api/auth/")) {
      showSignIn("Your session expired. Sign in to continue.");
    }
    const error = new Error(detail || "Request failed (" + response.status + ").");
    error.status = response.status;
    throw error;
  }
  return payload;
}

async function loadBoard() {
  if (!authenticated) return;
  if (dirty() && !confirm("Reload the saved board and discard your staged changes?")) return;
  retry.hidden = true;
  board.setAttribute("aria-busy", "true");
  busy = true;
  controls();
  if (draft) render();
  if (!draft) board.replaceChildren(element("p", "message", "Loading board..."));
  statusMessage("");
  try {
    draft = await request();
    boardSubmit = undefined;
    savedContent = content();
    statusMessage("All changes saved.");
  } catch (error) {
    const message = "Could not load the board. " + error.message;
    if (!draft) board.replaceChildren(element("p", "message", message));
    else statusMessage(message, true);
    retry.hidden = false;
  } finally {
    busy = false;
    board.setAttribute("aria-busy", "false");
    if (draft) render();
    else controls();
  }
}

apply.addEventListener("click", async () => {
  if (busy || !canEdit() || !dirty()) return;
  busy = true;
  retry.hidden = true;
  board.setAttribute("aria-busy", "true");
  render();
  statusMessage("Saving changes...");
  const body = JSON.stringify(draft);
  boardSubmit = submitKey(boardSubmit, body);
  try {
    draft = await request({
      method: "PUT",
      headers: { "Content-Type": "application/json", "Idempotency-Key": boardSubmit.key },
      body,
    });
    boardSubmit = undefined;
    savedContent = content();
    statusMessage("All changes saved.");
  } catch (error) {
    statusMessage("Could not apply changes. " + error.message, true);
    retry.hidden = false;
  } finally {
    busy = false;
    board.setAttribute("aria-busy", "false");
    render();
  }
});

create.addEventListener("click", () => openTask());
team.addEventListener("click", () => {
  listMembers();
  teamDialog.showModal();
});
retry.addEventListener("click", loadBoard);
window.addEventListener("beforeunload", (event) => {
  if (!dirty()) return;
  event.preventDefault();
  event.returnValue = "";
});
function showSignIn(message = "") {
  authenticated = false;
  signInPanel.hidden = false;
  signOutButton.hidden = true;
  board.hidden = tabs.hidden = true;
  signInError.textContent = message;
  controls();
}

function clearBoard() {
  draft = savedContent = boardSubmit = draftSubmit = undefined;
  collapsedCards.clear();
  board.replaceChildren();
  tabs.replaceChildren();
  statusMessage("");
}

async function startSession(identity) {
  if (actor?.id !== identity.id || actor?.role !== identity.role) clearBoard();
  actor = identity;
  authenticated = true;
  signInPanel.hidden = true;
  signOutButton.hidden = false;
  board.hidden = tabs.hidden = false;
  if (draft) render();
  else await loadBoard();
}

signInForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = signInForm.querySelector('[type="submit"]');
  if (button.disabled) return;
  button.disabled = true;
  signInError.textContent = "";
  try {
    const identity = await request({
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(Object.fromEntries(new FormData(signInForm))),
    }, "/api/auth/login");
    signInForm.reset();
    await startSession(identity);
  } catch (error) {
    signInError.textContent = error.message;
  } finally {
    signInForm.elements.password.value = "";
    button.disabled = false;
  }
});

signOutButton.addEventListener("click", async () => {
  if (dirty() && !confirm("Sign out and discard staged changes?")) return;
  signOutButton.disabled = true;
  try {
    await request({ method: "POST" }, "/api/auth/logout");
    clearBoard();
    actor = undefined;
    showSignIn();
  } catch (error) {
    statusMessage(error.message, true);
  } finally {
    signOutButton.disabled = false;
  }
});

request(undefined, "/api/auth/session").then(startSession).catch((error) => {
  showSignIn(error.status === 401 ? "" : error.message);
});

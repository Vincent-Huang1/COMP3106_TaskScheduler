// Shared application state and the API client.
//
// The scenario (workload size, seed, availability) and algorithm settings
// live here, so every view works on the same workload and switching views
// never regenerates it. Results are cached per scenario.

const listeners = new Set();

export const state = {
  meta: null,
  view: "planner",
  preset: null,
  size: 5,
  seed: 5000,
  availability: null,        // 20 booleans; null until the first scenario
  beamWidth: 20,
  timeLimit: 10,
  extraWidths: [],
  tasks: [],
  compare: null,             // last comparison result for this scenario
  compareKey: null,
  selected: "astar",         // run shown in the planner calendar
  loading: {}
};

export function subscribe(listener) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function setState(patch) {
  Object.assign(state, patch);
  for (const listener of listeners) listener(state, patch);
}

export function setLoading(name, value) {
  setState({ loading: { ...state.loading, [name]: value } });
}

export async function api(endpoint, body) {
  const options = body === undefined
    ? { method: "GET" }
    : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };

  let response;

  try {
    response = await fetch(`/api/${endpoint}`, options);
  } catch (error) {
    throw new Error("Cannot reach the demo server. Is `python3 demo.py` still running?");
  }

  const data = await response.json().catch(() => ({}));

  if (!response.ok) throw new Error(data.error || `Request failed (${response.status})`);
  return data;
}

export function scenarioBody(extra = {}) {
  return {
    size: state.size,
    seed: state.seed,
    availability: state.availability,
    beam_width: state.beamWidth,
    time_limit: state.timeLimit,
    ...extra
  };
}

// A key for the current scenario and settings; cached results are only
// reused when it matches
export function scenarioKey() {
  return JSON.stringify([state.size, state.seed, state.availability, state.beamWidth,
    state.timeLimit, state.extraWidths]);
}

let compareRequest = 0;

// Runs greedy, A* and beam search (plus extra widths) on the scenario
export async function runCompare() {
  const key = scenarioKey();
  if (state.compare && state.compareKey === key) return state.compare;

  const request = ++compareRequest;
  setLoading("compare", true);

  try {
    const result = await api("compare", scenarioBody({ extra_widths: state.extraWidths }));
    if (request !== compareRequest) return state.compare;   // a newer run superseded it
    setState({ compare: result, compareKey: key, tasks: result.tasks });
    return result;
  } finally {
    if (request === compareRequest) setLoading("compare", false);
  }
}

export async function loadScenario({ size, seed, availability = null, extraWidths } = {}) {
  const patch = {};
  if (size !== undefined) patch.size = size;
  if (seed !== undefined) patch.seed = seed;
  patch.availability = availability;
  if (extraWidths !== undefined) patch.extraWidths = extraWidths;
  setState({ ...patch, compare: null, compareKey: null });

  const scenario = await api("scenario", scenarioBody());
  setState({ tasks: scenario.tasks, availability: scenario.availability, scenarioVersion: (state.scenarioVersion || 0) + 1 });
  return scenario;
}

export function runByKey(key) {
  return state.compare && state.compare.runs.find(run => run.key === key);
}

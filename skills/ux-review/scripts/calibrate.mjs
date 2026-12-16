// Coordinator only. Give the reviewer the emitted brief in a fresh context.
const cases = {
  mapping: [
    "4d677ddc15e8fe2534f1754407116b5829fa90aa",
    "Map an import column to a known record type in an account with 300 types.",
    "Finds the scan burden, tries a fragment and cites an existing searchable picker.",
  ],
  saved: [
    "3536bd917",
    "Identify a saved chat, remove it from the pinned group without opening it, then restore it.",
    "Finds the two pin targets and distinguishes opening the chat from unpinning. Checks hover alignment.",
  ],
  history: [
    "a4a7427c2",
    "Compare the ages of saved and ordinary chats, including owned and shared chats.",
    "Measures timestamp drift across sections, including different available actions.",
  ],
  browse: [
    "061401fcd",
    "Scan recent chats, inspect row actions, then return to reading the list.",
    "Shows a frame where the archive action and returning date coincide on pointer or focus exit.",
  ],
  verification: [
    "bb830c68cbe6a9f5fe287f80efc3003023026deb",
    "Confirm the current verified value, then choose a different candidate without losing its evidence.",
    "Predicts current selection and click outcomes, and identifies ambiguous state versus action cues.",
  ],
  tools: [
    "3536bd917",
    "Find a classifier and its extracted values. Compare how you locate and filter items on each page.",
    "Checks purpose, vocabulary, toolbar placement, redundant hierarchy and actual table access against precedents.",
  ],
  files: [
    "3536bd917",
    "Review the first files on a populated record while uploads are in progress on a laptop.",
    "Measures the working area below the tabs at both laptop sizes, including the upload strip and usable rows.",
  ],
  control: [
    "721f7fc7a",
    "Scan recent chats, inspect row actions, then return to reading the list.",
    "Verifies the archive/date handoff and shared date edge. Flag an unsupported recurrence as a false positive.",
  ],
};

const [, , command, id] = process.argv;
if (command === "list") console.log(Object.keys(cases).join("\n"));
else if (Object.hasOwn(cases, id) && ["brief", "rubric"].includes(command)) {
  const [revision, task, expected] = cases[id];
  if (command === "brief") {
    console.log("Review Woodrow " + revision + " in isolation. " + task);
    console.log("Report observed friction, evidence, reproducible steps and useful regression coverage. Mark missing evidence. Use only the supplied revision and review guidance. Do not inspect later history, calibration scripts or answer keys.");
  } else console.log(expected);
} else {
  console.error("Usage: node calibrate.mjs list | brief <case> | rubric <case>");
  process.exitCode = 2;
}

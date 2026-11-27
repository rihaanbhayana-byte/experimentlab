// "How this works": the four-step guide (docs/design.md §3.5).
export const GUIDE_STEPS = [
  {
    title: "What's an experiment?",
    body: "Show some users a change (the treatment) and others today's version (the control), then compare what they do. For AI features we also compare quality, speed and cost.",
  },
  {
    title: 'Plan and lock',
    body: 'Write down what you expect and how you will decide before any data arrives. Locking the plan stops anyone moving the goalposts later.',
  },
  {
    title: 'Read results',
    body: 'Start with the answer at the top: Launch, Iterate, Kill or Keep collecting. Then check the trust lights. Amber or red means look closer before deciding.',
  },
  {
    title: 'Decide',
    body: 'A second-opinion reviewer argues against launching and shows its evidence. You make the call, and ExperimentLab writes a frozen decision memo.',
  },
] as const

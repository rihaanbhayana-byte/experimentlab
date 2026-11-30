// Copy for the public landing page (docs/design.md §5.1). Only entry points that work
// today: the Playground (Part 3, D-058) leads; the tour card arrives in Part 4.
export const LANDING = {
  hero: 'Know whether your AI feature actually worked.',
  sub: 'ExperimentLab tests AI features on behavior, quality, speed and cost together, with a locked plan, honest statistics and a reviewer that argues against launching.',
  openApp: 'Open the app',
  tryLive: 'Try it live',
  entries: {
    playground: {
      title: 'Play an experiment in 60 seconds',
      body: 'Three simulated experiments, each hiding a true effect. Play the days forward, resist the early win, ask the AI reviewer, decide, and see if you were right.',
      action: 'Try it live',
      note: 'No login, no token, no setup',
    },
    explore: {
      title: 'Explore a simulated example',
      body: 'Walk through finished experiments on simulated users: the plan, the results, the trust checks and the decision.',
      action: 'Explore the examples',
    },
    live: {
      title: "You're in an experiment right now",
      body: 'This page will run a live, pre-registered experiment on its visitors, with public results.',
      status: 'Starts with the public launch',
    },
  },
  screenshotAlt: 'The ExperimentLab overview with simulated example experiments',
  screenshotCaption: 'Simulated example',
  proofs: [
    { title: 'Locked plans', body: 'Hypothesis, metrics and decision rule are fingerprinted before any data arrives.' },
    { title: 'Trust checks', body: 'Broken splits, early peeking, fading effects and thin data are flagged on every result.' },
    { title: 'Second opinion', body: 'An AI reviewer argues against launching, and every number it writes is checked.' },
    { title: 'Offline vs online', body: 'See whether your eval scores predicted what real users did.' },
  ],
  footer: 'Free and open, running on free tiers. No sign-up and no cookies: the Playground keeps an anonymous sandbox token in your browser, and the sandbox is deleted after 24 hours. Every result shown is simulated.',
} as const

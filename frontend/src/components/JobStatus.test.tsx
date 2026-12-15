import { duration, jobs } from "./JobStatus";

test("durations are rounded like estimates", () => {
  expect(duration(0)).toBe("1 s");
  expect(duration(45)).toBe("45 s");
  expect(duration(372)).toBe("6 min");
  expect(duration(3900)).toBe("1 h 5 min");
  expect(duration(7200)).toBe("2 h");
});

test("Croatian plural of jobs", () => {
  expect([1, 2, 4, 5, 11, 12, 21, 22, 25].map(jobs)).toEqual([
    "1 posao",
    "2 posla",
    "4 posla",
    "5 poslova",
    "11 poslova",
    "12 poslova",
    "21 posao",
    "22 posla",
    "25 poslova",
  ]);
});

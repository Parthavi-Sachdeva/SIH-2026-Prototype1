# Demo test plan

Test the system with one/two people, varied lighting, side and elevated camera positions, glasses, masks, writing posture, stretching, temporary camera occlusion, leaving the frame, and covering the eyes/mouth. Record expected and observed alerts plus latency from trigger to dashboard event.

For false-positive mitigation, show judges that a student looking aside briefly, adjusting glasses, stretching, or writing does not automatically create a case: all rules have duration thresholds, cooldowns, clear explanations, and a proctor decision of pending/dismissed/escalated.

Measure latency with a stopwatch or browser timestamps over ten trials. Report median and worst-case detection-to-dashboard time, hardware, lighting, and webcam resolution. Do not claim accuracy without a labelled test set.

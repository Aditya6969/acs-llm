# Product Boundary and Use-Case Definition v0.1

## 1. Working Product Name

**ACS Readiness LLM Model**
Marketing name: **TBD**

The current working name describes the core system: an LLM-powered readiness engine built around the FAA Airman Certification Standards.

---

## 2. Product Concept

ACS Readiness LLM Model is a student-facing self-study system that helps pilot applicants prepare for checkrides by turning ACS tasks into interactive, checkride-style learning sessions.

The student selects a lesson or ACS task, enters a chat-based practice session, answers checkride-style questions, receives AI-generated evaluation and feedback, and has progress automatically logged against the relevant ACS task elements.

The system is designed to do most of the organizational work for the student. Instead of requiring the student to manually interpret the ACS, build a study plan, track weak areas, or determine what to review next, the product should structure the learning path, evaluate performance, and maintain progress records automatically.

---

## 3. First Release Scope

The first release will focus on:

**Instrument Rating Airplane**

Future planned expansions include:

1. Private Pilot
2. Commercial Pilot

Expansion order after Instrument: **TBD**

The initial product should be designed so that the same underlying ACS engine can later support Private and Commercial checkride preparation without rebuilding the entire system.

---

## 4. Primary User

The first user is a student pilot preparing for a checkride, beginning with the Instrument Rating Airplane.

The product is intended for student use only in the initial version.

The system is not intended to replace a CFI, CFII, ground instructor, flight school, or DPE. It is a self-study and readiness-support tool that helps the student prepare more efficiently before or alongside formal instruction.

Exact first user stage:

**TBD**

Possible stages include:

* early instrument training
* mid-training
* checkride-prep phase
* all throughout training

---

## 5. Core Problem

Students often do not naturally study according to the ACS structure, even though the ACS is the final assessment standard used during the checkride.

The problem is not simply lack of available content. The ACS and many supporting FAA references are publicly available. The gap is that students often lack a system that:

* converts ACS tasks into usable study sessions
* asks checkride-style questions
* evaluates answers against ACS expectations
* identifies weak areas
* tracks progress by task
* tells the student what still needs work
* reduces the burden of manually organizing checkride preparation

The product solves this by turning the ACS into an interactive, evaluated, progress-tracked curriculum.

---

## 6. Product Promise

The product helps students understand, practice, and measure their readiness against ACS tasks through interactive checkride-style sessions.

The system should make checkride preparation feel simpler by handling the structure, evaluation, feedback, and progress tracking automatically.

The product should help answer:

* What ACS task am I working on?
* What kind of checkride questions could I face?
* How well did I answer?
* What did I miss?
* What should I review?
* How much progress have I made on this task?
* Which ACS areas still need work?

---

## 7. Product Non-Promise

The product must not promise or imply that it:

* replaces a CFI or CFII
* replaces formal flight or ground instruction
* replaces a DPE
* guarantees checkride success
* provides an official FAA evaluation
* provides endorsements
* certifies readiness for a checkride
* makes real-world operational flight decisions
* acts as a legal or regulatory authority

The system may support readiness assessment, but final instructional judgment remains with the student’s instructor and the FAA practical test process.

---

## 8. Core User Flow

The intended core flow is:

1. Student logs in.
2. Student selects certificate/rating track.
3. Student selects a lesson or ACS task.
4. Student enters a chat-based practice session.
5. AI asks an ACS-aligned checkride-style question.
6. Student answers in natural language.
7. AI evaluates the answer.
8. AI provides feedback.
9. AI identifies missed concepts or weak reasoning.
10. AI logs progress automatically.
11. Student receives a progress percentage for the relevant ACS task.
12. The system updates the student’s overall ACS readiness profile.

The interaction should feel lightweight for the student. The student should not need to manually tag ACS elements, calculate progress, or organize their own mastery map.

---

## 9. Primary Use Cases

### Use Case 1: Select a Lesson

The student selects a lesson or ACS task from the product interface.

The lesson should be connected to specific ACS areas, tasks, and elements.

The product should present the lesson in a student-friendly way, not merely reproduce the ACS text.

---

### Use Case 2: Enter ACS Chat Session

After selecting a lesson, the student enters a chat experience.

The AI begins asking checkride-style questions relevant to the selected ACS task.

Questions should feel like realistic oral-exam prompts, not generic flashcards.

The AI should be able to ask follow-up questions depending on the student’s answer.

---

### Use Case 3: Evaluate Student Answer

After the student responds, the AI evaluates the answer against the relevant ACS task expectations.

The evaluation should consider:

* whether the answer is correct
* whether it is complete
* whether it demonstrates practical understanding
* whether the student missed important risk-management considerations
* whether the answer would be acceptable in a checkride-style oral discussion
* whether the student needs more review before moving on

Exact grading dimensions: **TBD**

---

### Use Case 4: Provide Feedback

The AI gives feedback immediately after evaluation.

Feedback should include:

* what the student got right
* what was incomplete or incorrect
* what concept needs review
* what a stronger answer would include
* what ACS task or element the answer relates to
* what the student should focus on next

The feedback should be instructional, not just corrective.

---

### Use Case 5: Log Progress Automatically

The system automatically records performance after each interaction.

The student should not need to manually track their own ACS progress.

Progress should be logged by:

* certificate/rating
* ACS area of operation
* ACS task
* ACS element, if available
* lesson
* question attempt
* answer quality
* missed concepts
* improvement over time

---

### Use Case 6: Show Progress Percentage

The product should display a progress percentage for every ACS task.

Each task should have a visible readiness/progress indicator.

Example:

* Task A: 72%
* Task B: 41%
* Task C: 88%

The exact formula for progress percentage is **TBD**.

The percentage should likely account for more than simple completion. It may eventually include performance quality, recency, repeated success, difficulty, and coverage of task elements.

---

## 10. MVP Functional Scope

The first version should include:

* Instrument Rating Airplane track
* ACS task/lesson selection
* chat-based checkride question practice
* AI-generated follow-up questions
* AI answer evaluation
* AI feedback
* automatic progress logging
* task-level progress percentage
* student dashboard
* progress by ACS task

The system should prioritize ease of use. The student should be able to start studying quickly with minimal setup.

---

## 11. MVP Out of Scope

The first version should not include:

* CFI dashboard
* flight school dashboard
* endorsements
* official pass/fail checkride simulation
* replacement for instruction
* real-world flight decision-making
* official FAA readiness certification

Additional exclusions are **TBD**.

---

## 12. Product Design Principle

The product should minimize the student’s planning burden.

The student should not need to know how to manually interpret or organize the ACS. The product should make the ACS actionable by converting it into:

* lessons
* questions
* feedback
* progress
* readiness indicators
* next-step guidance

The product should feel like:

> “Pick what you want to study, answer realistic questions, get evaluated, and see your ACS progress update automatically.”

---

## 13. Initial Success Definition

A successful first version allows an instrument student to:

* choose an ACS-linked lesson
* complete a chat-based practice session
* receive useful feedback
* see progress automatically logged
* understand their progress percentage for the relevant ACS task
* know what areas need more work

The product succeeds if it makes ACS-based self-study easier, more structured, and more measurable than studying from static resources alone.

---

## 14. Open Decisions

The following decisions still need to be defined:

1. Final product/marketing name
2. Exact first user stage
3. Whether the MVP is for early training, checkride prep, or both
4. Whether students can export progress reports to CFIs
5. Whether every AI explanation must cite FAA sources
6. Exact grading rubric dimensions
7. Exact progress percentage formula
8. Whether task progress is based on completion, performance, recency, or all three
9. Whether the system should include source-backed explanations in MVP
10. Whether aircraft or avionics-specific customization is included in MVP
11. Whether the product should include diagnostic assessment before lessons
12. Whether users can freely choose lessons or whether the system recommends the next lesson
13. Whether the product uses pass/fail language or only progress/readiness language
14. What is explicitly excluded from V1 beyond CFI/DPE replacement

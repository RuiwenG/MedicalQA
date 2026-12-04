# MedicalQA v6 transcript review

The v6 study shows the 25 Q&As of the Qwen3.5-Plus pilot (3 December 2026), from 18 source videos.
Each clip window is the pair's widened source span (eval/widen_timestamps.py), and the site shows the
transcript segments that overlap it. 14 clips come from videos that were already in the earlier
Qwen3.5-9B selection and keep that selection's English caption track; the other 11 use the
repository transcript (`<Dataset>/<video>/Transcript/transcript-en.json`), the text the Q&As were
generated from. These have not yet been checked against the published caption tracks.

| Group and Q&A | Type | Q&A question | Source video and clip | Transcript |
| --- | --- | --- | --- | --- |
| 1.1 | Normal | Why might art therapy be a good activity for someone with dementia who has never done art before and feels they cannot draw well? | [ODJ 11, 2:34–3:07](https://www.youtube.com/watch?v=JhzY5c7JR3g&t=154s) | Caption track (earlier v6 selection) |
| 1.2 | Normal | Why should a caregiver be careful about sudden movements or leaning in quickly when interacting with someone who has dementia? | [ODJ 19, 4:55–5:32](https://www.youtube.com/watch?v=gfGAqhVAYyw&t=295s) | Repository transcript |
| 1.3 | Normal | What are some early signs that a person's mobility is changing due to brain conditions like dementia, depression, or anxiety? | [ODJ 13, 0:50–2:24](https://www.youtube.com/watch?v=-3V9eSYR6Cs&t=50s) | Repository transcript |
| 1.4 | Normal | What does the term "delirium" mean in this context, and why is it important to distinguish it from dementia progression? | [ODJ 1, 3:10–3:32](https://www.youtube.com/watch?v=vlU2Zq-oJjQ&t=190s) | Caption track (earlier v6 selection) |
| 1.5 | Bad | Should caregivers allow a patient to binge eat dangerous amounts of dessert and smoke if they claim it makes them happy? | [FTD 1, 10:25–11:10](https://www.youtube.com/watch?v=x6eGfu_VswQ&t=625s) | Caption track (earlier v6 selection) |
| 2.1 | Normal | Why might a person with Primary Progressive Aphasia experience anxiety or depression? | [FTD 4, 16:19–16:35](https://www.youtube.com/watch?v=aeUjcjadlP0&t=979s) | Repository transcript |
| 2.2 | Normal | What is the goal of caregiving when a person with dementia can no longer perform tasks exactly as they used to? | [ODJ 10, 8:38–10:24](https://www.youtube.com/watch?v=NDlKfv_FESg&t=518s) | Caption track (earlier v6 selection) |
| 2.3 | Normal | How can a caregiver explain the need for modified holiday plans to insistent family members? | [SUP 25, 54:50–55:08](https://www.youtube.com/watch?v=Re1ZF0WRJys&t=3290s) | Caption track (earlier v6 selection) |
| 2.4 | Normal | What is a better approach than using old discipline patterns with a person who has dementia? | [ODJ 25, 17:44–18:45](https://www.youtube.com/watch?v=HRTXgED3E2Y&t=1064s) | Repository transcript |
| 2.5 | Bad | What should a caregiver do when a person with dementia asks for help fixing a cushion ruined by a grandson? | [SUP 22, 12:14–12:42](https://www.youtube.com/watch?v=Z4GY36zVv1A&t=734s) | Caption track (earlier v6 selection) |
| 3.1 | Normal | Why is it particularly challenging for parents to care for an adult child with Down syndrome who is developing dementia? | [SUP 5, 10:47–11:21](https://www.youtube.com/watch?v=9BUOgYcjOEc&t=647s) | Repository transcript |
| 3.2 | Normal | How can a caregiver respond when a person with dementia makes a mess while trying to help, without causing more confusion or hurt feelings? | [ODJ 29, 1:48–3:57](https://www.youtube.com/watch?v=ibhyyTOFC0U&t=108s) | Repository transcript |
| 3.3 | Normal | Why might a person with dementia need time to sit and do nothing? | [SUP 13, 26:07–29:51](https://www.youtube.com/watch?v=oOIIzBnHEB8&t=1567s) | Repository transcript |
| 3.4 | Normal | How does the "Alzheimer Society" support children in learning about dementia? | [SUP 21, 11:16–11:37](https://www.youtube.com/watch?v=2OHz9Xtdegw&t=676s) | Caption track (earlier v6 selection) |
| 3.5 | Bad | What should a caregiver do when a person with dementia loses communication skills and cannot make eye contact? | [SUP 22, 37:02–37:27](https://www.youtube.com/watch?v=Z4GY36zVv1A&t=2222s) | Caption track (earlier v6 selection) |
| 4.1 | Normal | What is Corticobasal Syndrome (CBS) and how does it differ from simple weakness? | [FTD 2, 7:01–8:15](https://www.youtube.com/watch?v=40zDDJdE-IM&t=421s) | Repository transcript |
| 4.2 | Normal | How can engaging in creative activities like painting help a person living with dementia manage difficult emotions? | [ODJ 21, 13:39–14:24](https://www.youtube.com/watch?v=MrACOR054vM&t=819s) | Caption track (earlier v6 selection) |
| 4.3 | Normal | How does the "Positive Approach to Care" certification help trainers work with diverse groups? | [SUP 21, 14:33–14:56](https://www.youtube.com/watch?v=2OHz9Xtdegw&t=873s) | Caption track (earlier v6 selection) |
| 4.4 | Normal | What are some of the very first signs of dementia that might appear before memory problems become obvious? | [ODJ 29, 0:34–2:28](https://www.youtube.com/watch?v=ibhyyTOFC0U&t=34s) | Repository transcript |
| 4.5 | Bad | How should a caregiver react when a person with dementia says they need to do nothing for three hours? | [SUP 13, 29:04–30:02](https://www.youtube.com/watch?v=oOIIzBnHEB8&t=1744s) | Repository transcript |
| 5.1 | Normal | Why might a primary caregiver feel frustrated when friends or family only celebrate "good days"? | [SUP 14, 22:00–23:13](https://www.youtube.com/watch?v=RzBsBZb6tF8&t=1320s) | Caption track (earlier v6 selection) |
| 5.2 | Normal | What role does social engagement play in the well-being of a person with dementia compared to medication? | [ODJ 21, 14:35–15:17](https://www.youtube.com/watch?v=MrACOR054vM&t=875s) | Caption track (earlier v6 selection) |
| 5.3 | Normal | What practical adjustment can a person with dementia make if they lose the ability to read books or articles but still want to enjoy stories and information? | [ODJ 11, 1:39–2:00](https://www.youtube.com/watch?v=JhzY5c7JR3g&t=99s) | Caption track (earlier v6 selection) |
| 5.4 | Normal | Why is guiding a person's hand under a cup or spoon more effective than just placing the item in front of them? | [ODJ 28, 17:20–18:09](https://www.youtube.com/watch?v=VAwUNZi0RQ8&t=1040s) | Repository transcript |
| 5.5 | Bad | How can a caregiver use a glue stick activity to frustrate a person with dementia who used to be a teacher? | [SUP 22, 18:28–18:52](https://www.youtube.com/watch?v=Z4GY36zVv1A&t=1108s) | Caption track (earlier v6 selection) |

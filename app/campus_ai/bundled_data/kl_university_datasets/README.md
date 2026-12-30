# KL University (KLEF) campus-assistant datasets

Built from public KL University pages (official fee, hostel, library, calendar and admissions pages) plus your KLERP screenshot.
Every row has a `source_id` that maps to `sources.csv`. Facts were rewritten in my own words, not copied from the pages.

## Files
| File | Use |
|---|---|
| faq_qa.csv | Main Q&A set (question paraphrases share a `group_id`) |
| finetune_instructions.csv | instruction,input,output for LLM fine-tuning (LoRA etc.) |
| rag_chunks.csv | One chunk per fact for a retrieval (RAG) index |
| intents.csv | text,intent for a classifier (17 intents) |
| conversations.csv | Multi-turn dialogues |
| programs_fees.csv, scholarships.csv, hostel_fees.csv | 2026-27 official fee tables (Vijayawada + Hyderabad) |
| hostel_info, library_info, placements, academic_rules | Topic facts with confidence flags |
| academic_calendar_2025_26.csv, events_and_clubs.csv | Calendar pattern, fests, clubs |
| erp_modules.csv, support_routing.csv | ERP menu (from your screenshot) and who handles which issue |
| university_facts.csv, sources.csv | General facts and source list |

## Train/validation split
Split by `group_id`, not by row, otherwise paraphrases of the same question leak into validation.

## Known gaps and cautions
1. **No ERP data.** The ERP is behind a login and blocks automated access, so nothing was read from it. Module descriptions are inferred from menu names (see `confidence`). Two menu items were cut off in the screenshot.
2. **Personal data is out of scope.** Answers about your own attendance, CGPA or fees point users to the ERP. Your roll number was not used anywhere.
3. **2026-27 academic calendar** PDFs are image-only, so exact dates could not be extracted. The 2025-26 calendar is included as a pattern; replace it with real 2026-27 dates.
4. **Missing:** faculty list, course/syllabus lists, timetables and exam timetables need an ERP export or department pages (not fetched).
5. **Source conflicts:** pincode (522 502 vs 522 302), lateral-entry duration (fee page prints 4 yrs, admissions page says 3), library statistics vary between documents, and the Nilagiri hostel table was garbled on the page. These rows are marked medium confidence.
6. **Accreditation row:** `university_facts.csv` includes the 2025 NAAC controversy from a third-party encyclopedia. Decide whether your assistant should say this; the FAQ answer is worded neutrally and tells users to check the official page.
7. Placement numbers mix official, press-release and aggregator figures; `confidence` shows which.
8. Fees and dates change every year. Re-check the sources before deploying.

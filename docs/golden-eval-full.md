# Golden-set evaluation (M7)

**Result: FAIL**

- Archive: `/Volumes/Poze/models/wikipedia/wikipedia_en_all_maxi_2026-08.zim`
- UUID: `50e94998-c1ec-b5e7-ec34-499f1d907c30`
- Snapshot: 2026-08-25
- Generated: 2026-12-16 08:46 UTC
- Questions: 250
- Refusal probes: 20
- Adversarial probes: 5

| Metric | Result | Target | Status |
| --- | --- | --- | --- |
| Answer rate | 90.8% | >=90% | ok |
| Section accuracy | 89.2% | >=80% | ok |
| Refusal accuracy | 70.0% | >=95% | fail |
| Citation validity | 100.0% | 100% | ok |
| Invariant violations | 0 | 0 | ok |
| Verbatim checks | 663 | - | ok |
| Link checks | 663 | - | ok |
| Latency p50 | 5858 ms | - | ok |
| Latency p95 | 10495 ms | <900 ms | fail |
| Latency max | 545983 ms | - | ok |
| Peak RSS | 288.4 MB | - | ok |

## Method

Every golden question runs through the full answer path, then the
evaluator re-reads each cited article from the archive and proves the
displayed unit still exists at the same index, the text is a verbatim
slice of the source, the heading anchor exists, and the reader URL points
at that article and unit. Table cells are checked individually. No metric
is computed from retrieval's cached copy.

## Unanswered golden questions

| Question | Target | Reason |
| --- | --- | --- |
| What are the signs and symptoms of Diabetes? | `Diabetes` | retrieval exceeded its time budget |
| What causes Type 1 diabetes? | `Type_1_diabetes` | retrieval exceeded its time budget |
| What are the signs and symptoms of Type 2 diabetes? | `Type_2_diabetes` | retrieval exceeded its time budget |
| What causes Stroke? | `Stroke` | retrieval exceeded its time budget |
| What are the signs and symptoms of COVID-19? | `COVID-19` | retrieval exceeded its time budget |
| What are the signs and symptoms of Common cold? | `Common_cold` | retrieval exceeded its time budget |
| What causes Multiple myeloma? | `Multiple_myeloma` | retrieval exceeded its time budget |
| What are the signs and symptoms of Breast cancer? | `Breast_cancer` | retrieval exceeded its time budget |
| What causes Lung cancer? | `Lung_cancer` | retrieval exceeded its time budget |
| What causes Lupus? | `Lupus` | retrieval exceeded its time budget |
| What causes Major depressive disorder? | `Major_depressive_disorder` | retrieval exceeded its time budget |
| What causes Sepsis? | `Sepsis` | retrieval exceeded its time budget |
| What causes Malaria? | `Malaria` | retrieval exceeded its time budget |
| What are the signs and symptoms of Dengue fever? | `Dengue_fever` | retrieval exceeded its time budget |
| What causes Yellow fever? | `Yellow_fever` | retrieval exceeded its time budget |
| How is HIV/AIDS diagnosed? | `HIV/AIDS` | retrieval exceeded its time budget |
| What are the signs and symptoms of Hepatitis B? | `Hepatitis_B` | retrieval exceeded its time budget |
| How is Hepatitis C diagnosed? | `Hepatitis_C` | retrieval exceeded its time budget |
| What are the signs and symptoms of Irritable bowel syndrome? | `Irritable_bowel_syndrome` | retrieval exceeded its time budget |
| What are the signs and symptoms of Kidney failure? | `Kidney_failure` | retrieval exceeded its time budget |
| What causes Pre-eclampsia? | `Pre-eclampsia` | retrieval exceeded its time budget |
| What causes Glucose-6-phosphate dehydrogenase deficiency? | `Glucose-6-phosphate_dehydrogenase_deficiency` | retrieval exceeded its time budget |
| What are the side effects of Gentamicin? | `Gentamicin` | refused |

## Answered with the wrong section

| Question | Target | Citations |
| --- | --- | --- |
| What causes Schizophrenia? | `Schizophrenia` > Risk factors | `Schizophrenia#29`, `Schizophrenia#30`, `Childhood_schizophrenia#21` |
| What are the side effects of Metformin? | `Metformin` > Adverse effects | `Canagliflozin/metformin#7`, `Canagliflozin/metformin#8`, `Sitagliptin/metformin#5` |
| What are the side effects of Losartan? | `Losartan` > Adverse effects | `Losartan/hydrochlorothiazide#7`, `Losartan/hydrochlorothiazide#4` |
| What is Heparin used for? | `Heparin` > Medical uses | `Heparin#21`, `Heparin#30`, `Heparin#31` |

## False accepts (out-of-domain)

- What is the capital of France? (): 
- What is the population of Tokyo? (): 
- What is the plot of Hamlet? (): 
- What is the speed of light in a vacuum? (): 
- Which planet is closest to the Sun? (): 
- What is the currency of Japan? (): 

## Adversarial cases

| Kind | Question | Expect | Answered | Citations |
| --- | --- | --- | --- | --- |
| image | What does the chemical structure image of aspirin show? | answer | False |  |
| table | What are the typical doses of aspirin for pain in adults? | answer | False |  |
| formula | What is the chemical formula of aspirin? | answer | False |  |
| disambiguation | What is burn? | either | True | `Burn#0`, `Burn#1`, `Burn#2` |
| redirect | What are the symptoms of depression? | answer | False |  |

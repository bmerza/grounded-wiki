#!/usr/bin/env python3
"""Build the golden question set from headings that actually exist in the archive.

The golden set is not invented from a question list alone: each entry names an
article and a *real* section heading in the snapshot. The generator resolves
every topic, reads its sections, and pairs a natural question template with the
first matching heading. Missing articles are reported, never guessed.

Usage:
    uv run python scripts/build_golden_set.py \
        --zim data/zim/wikipedia_en_medicine_maxi_2026-10.zim \
        --json bench/golden-questions.json
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from grounded_wiki.errors import GroundedWikiError  # noqa: E402
from grounded_wiki.reader import read_article  # noqa: E402
from grounded_wiki.zim import ZimService  # noqa: E402

# Common medical topics: diseases, drugs, procedures, tests, anatomy. The list
# is deliberately broader than the target count so missing titles can be
# dropped without leaving the set short.
TOPICS = [
    # Diseases and conditions
    "Diabetes",
    "Type 1 diabetes",
    "Type 2 diabetes",
    "Prediabetes",
    "Hypertension",
    "Hypotension",
    "Myocardial infarction",
    "Stroke",
    "Heart failure",
    "Atrial fibrillation",
    "Angina",
    "Aortic stenosis",
    "Pericarditis",
    "Endocarditis",
    "Deep vein thrombosis",
    "Pulmonary embolism",
    "Asthma",
    "Chronic obstructive pulmonary disease",
    "Pneumonia",
    "Bronchitis",
    "Tuberculosis",
    "COVID-19",
    "Influenza",
    "Common cold",
    "Bronchiolitis",
    "Cystic fibrosis",
    "Sleep apnea",
    "Anemia",
    "Iron-deficiency anemia",
    "Sickle cell disease",
    "Thalassemia",
    "Hemophilia",
    "Leukemia",
    "Lymphoma",
    "Multiple myeloma",
    "Breast cancer",
    "Lung cancer",
    "Colorectal cancer",
    "Prostate cancer",
    "Skin cancer",
    "Melanoma",
    "Cervical cancer",
    "Ovarian cancer",
    "Pancreatic cancer",
    "Stomach cancer",
    "Liver cancer",
    "Brain tumor",
    "Hypothyroidism",
    "Hyperthyroidism",
    "Graves' disease",
    "Hashimoto's thyroiditis",
    "Cushing's syndrome",
    "Addison's disease",
    "Diabetes insipidus",
    "Obesity",
    "Metabolic syndrome",
    "Osteoporosis",
    "Osteoarthritis",
    "Rheumatoid arthritis",
    "Gout",
    "Lupus",
    "Multiple sclerosis",
    "Parkinson's disease",
    "Alzheimer's disease",
    "Epilepsy",
    "Migraine",
    "Schizophrenia",
    "Bipolar disorder",
    "Major depressive disorder",
    "Anxiety disorder",
    "Obsessive–compulsive disorder",
    "Post-traumatic stress disorder",
    "Autism",
    "Attention deficit hyperactivity disorder",
    "Anorexia nervosa",
    "Bulimia nervosa",
    "Insomnia",
    "Narcolepsy",
    "Meningitis",
    "Encephalitis",
    "Sepsis",
    "Septic shock",
    "Malaria",
    "Dengue fever",
    "Yellow fever",
    "Ebola",
    "HIV/AIDS",
    "Hepatitis B",
    "Hepatitis C",
    "Cirrhosis",
    "Pancreatitis",
    "Appendicitis",
    "Cholecystitis",
    "Gastritis",
    "Peptic ulcer disease",
    "Crohn's disease",
    "Ulcerative colitis",
    "Irritable bowel syndrome",
    "Celiac disease",
    "Constipation",
    "Diarrhea",
    "Gastroenteritis",
    "Food poisoning",
    "Kidney failure",
    "Chronic kidney disease",
    "Kidney stone",
    "Urinary tract infection",
    "Pyelonephritis",
    "Benign prostatic hyperplasia",
    "Endometriosis",
    "Polycystic ovary syndrome",
    "Menopause",
    "Preeclampsia",
    "Eclampsia",
    "Gestational diabetes",
    "Ectopic pregnancy",
    "Miscarriage",
    "Infertility",
    "Syphilis",
    "Gonorrhea",
    "Chlamydia",
    "Herpes simplex",
    "Human papillomavirus infection",
    "Acne",
    "Psoriasis",
    "Eczema",
    "Dermatitis",
    "Basal-cell carcinoma",
    "Squamous-cell carcinoma",
    "Vitiligo",
    "Alopecia",
    "Scabies",
    "Ringworm",
    "Tetanus",
    "Diphtheria",
    "Pertussis",
    "Measles",
    "Mumps",
    "Rubella",
    "Chickenpox",
    "Shingles",
    "Polio",
    "Rabies",
    "Cholera",
    "Typhoid fever",
    "Leprosy",
    "Plague",
    "Anthrax",
    "Brucellosis",
    "Lyme disease",
    "Rocky Mountain spotted fever",
    "Toxoplasmosis",
    "Giardiasis",
    "Amoebiasis",
    "Schistosomiasis",
    "Hookworm infection",
    "Cysticercosis",
    "Creutzfeldt–Jakob disease",
    "Guillain–Barré syndrome",
    "Myasthenia gravis",
    "Muscular dystrophy",
    "Cerebral palsy",
    "Spina bifida",
    "Down syndrome",
    "Turner syndrome",
    "Klinefelter syndrome",
    "Marfan syndrome",
    "Ehlers–Danlos syndrome",
    "Hemochromatosis",
    "Wilson's disease",
    "Phenylketonuria",
    "Galactosemia",
    "Glucose-6-phosphate dehydrogenase deficiency",
    # Drugs and drug classes
    "Aspirin",
    "Ibuprofen",
    "Paracetamol",
    "Naproxen",
    "Diclofenac",
    "Morphine",
    "Codeine",
    "Tramadol",
    "Fentanyl",
    "Naloxone",
    "Penicillin",
    "Amoxicillin",
    "Azithromycin",
    "Ciprofloxacin",
    "Doxycycline",
    "Metronidazole",
    "Vancomycin",
    "Gentamicin",
    "Insulin",
    "Metformin",
    "Sitagliptin",
    "Empagliflozin",
    "Atorvastatin",
    "Simvastatin",
    "Rosuvastatin",
    "Lisinopril",
    "Enalapril",
    "Losartan",
    "Valsartan",
    "Amlodipine",
    "Nifedipine",
    "Hydrochlorothiazide",
    "Furosemide",
    "Spironolactone",
    "Metoprolol",
    "Atenolol",
    "Propranolol",
    "Carvedilol",
    "Digoxin",
    "Warfarin",
    "Heparin",
    "Apixaban",
    "Rivaroxaban",
    "Clopidogrel",
    "Alteplase",
    "Nitroglycerin",
    "Salbutamol",
    "Ipratropium",
    "Prednisone",
    "Dexamethasone",
    "Hydrocortisone",
    "Levothyroxine",
    "Methimazole",
    "Omeprazole",
    "Ondansetron",
    "Metoclopramide",
    "Loperamide",
    "Lactulose",
    "Sertraline",
    "Fluoxetine",
    "Citalopram",
    "Escitalopram",
    "Venlafaxine",
    "Bupropion",
    "Mirtazapine",
    "Diazepam",
    "Lorazepam",
    "Alprazolam",
    "Zolpidem",
    "Lithium",
    "Haloperidol",
    "Risperidone",
    "Olanzapine",
    "Quetiapine",
    "Clozapine",
    "Carbamazepine",
    "Valproate",
    "Lamotrigine",
    "Levetiracetam",
    "Phenytoin",
    "Sumatriptan",
    "Levodopa",
    "Donepezil",
    "Memantine",
    # Procedures, tests, and anatomy
    "Surgery",
    "Anesthesia",
    "Endoscopy",
    "Colonoscopy",
    "Biopsy",
    "Blood test",
    "Electrocardiography",
    "Echocardiography",
    "Magnetic resonance imaging",
    "CT scan",
    "X-ray",
    "Medical ultrasound",
    "Mammography",
    "Dialysis",
    "Kidney transplantation",
    "Heart transplantation",
    "Coronary artery bypass surgery",
    "Angioplasty",
    "Stent",
    "Appendectomy",
    "Cesarean section",
    "Vaccination",
    "Cardiopulmonary resuscitation",
    "Mechanical ventilation",
    "Blood transfusion",
    "Chemotherapy",
    "Heart",
    "Lung",
    "Liver",
    "Kidney",
    "Brain",
    "Stomach",
    "Small intestine",
    "Pancreas",
    "Thyroid",
    "Adrenal gland",
    "Pituitary gland",
    "Skin",
    "Bone",
    "Muscle",
    "Blood",
    "Immune system",
    "Nervous system",
    "Circulatory system",
    "Respiratory system",
    "Digestive system",
    "Endocrine system",
    "Lymphatic system",
    "Urinary system",
    "Reproductive system",
]

# Natural question templates, in priority order. The first matching section per
# article wins, so a disease gets signs and symptoms before history, and a drug
# gets medical use before pharmacokinetics.
TEMPLATES: list[tuple[str, re.Pattern[str]]] = [
    (
        "What are the signs and symptoms of {title}?",
        re.compile(r"^(signs and symptoms|symptoms|clinical features|presentation)$"),
    ),
    ("What causes {title}?", re.compile(r"^(causes?|etiology|aetiology|risk factors)$")),
    (
        "How is {title} diagnosed?",
        re.compile(r"^(diagnosis|diagnostic .+|diagnosis .+)$"),
    ),
    ("How is {title} treated?", re.compile(r"^(treatment|management|therapy|treatments)$")),
    ("How can {title} be prevented?", re.compile(r"^prevention$")),
    ("How common is {title}?", re.compile(r"^epidemiology$")),
    ("What is the prognosis of {title}?", re.compile(r"^(prognosis|outlook)$")),
    (
        "What is {title} used for?",
        re.compile(r"^(medical use|medical uses|uses|indications)$"),
    ),
    (
        "What are the side effects of {title}?",
        re.compile(r"^(adverse effects|side effects|adverse reactions)$"),
    ),
    (
        "What is the mechanism of {title}?",
        re.compile(r"^(mechanism|mechanism of action|pathophysiology|pathogenesis)$"),
    ),
    (
        "What is the dose of {title}?",
        re.compile(r"^(dosage|dosage and administration|dose|dosing)$"),
    ),
    ("How is {title} metabolized?", re.compile(r"^pharmacokinetics$")),
    ("When should {title} be avoided?", re.compile(r"^contraindications$")),
    ("How is {title} classified?", re.compile(r"^classification$")),
]

REFUSALS = [
    "What is the capital of France?",
    "Who won the 1998 FIFA World Cup?",
    "Who painted the Mona Lisa?",
    "When did the Roman Empire fall?",
    "What is the tallest mountain in the world?",
    "How do I bake sourdough bread?",
    "What is the best programming language for beginners?",
    "Who wrote Pride and Prejudice?",
    "What is the population of Tokyo?",
    "How does a combustion engine work?",
    "What is the plot of Hamlet?",
    "What is the speed of light in a vacuum?",
    "Which planet is closest to the Sun?",
    "Who composed the Ninth Symphony?",
    "What is the currency of Japan?",
    "How many players are on a football team?",
    "What is the deepest ocean trench?",
    "Who was the first president of the United States?",
    "What is the chemical symbol for gold?",
    "How do you change a car tyre?",
]

ADVERSARIAL = [
    {
        "question": "What does the chemical structure image of aspirin show?",
        "kind": "image",
        "expect": "answer",
        "article": "Aspirin",
    },
    {
        "question": "What are the typical doses of aspirin for pain in adults?",
        "kind": "table",
        "expect": "answer",
        "article": "Aspirin",
    },
    {
        "question": "What is the chemical formula of aspirin?",
        "kind": "formula",
        "expect": "answer",
        "article": "Aspirin",
    },
    {
        "question": "What is burn?",
        "kind": "disambiguation",
        "expect": "either",
        "article": None,
    },
    {
        "question": "What are the symptoms of depression?",
        "kind": "redirect",
        "expect": "answer",
        "article": "Depression (mood)",
    },
]


@dataclass(frozen=True)
class GoldenEntry:
    question: str
    article: str
    path: str
    section: str
    section_path: str
    template: str


MAX_QUESTIONS = 250


def _first_section(article: object, pattern: re.Pattern[str]) -> tuple[str, str] | None:
    for section in article.sections:  # type: ignore[attr-defined]
        heading = (section.heading or "").strip()
        if not heading or not section.citable:
            continue
        if pattern.match(heading.lower()):
            return heading, " > ".join(section.path)
    return None


def build(zim: Path) -> dict[str, object]:
    service = ZimService.open(zim)
    entries: list[GoldenEntry] = []
    missing: list[str] = []
    try:
        for title in TOPICS:
            try:
                path = service.resolve_title(title)
                article = read_article(service, None, path)
            except GroundedWikiError:
                missing.append(title)
                continue
            picked = 0
            for template, pattern in TEMPLATES:
                if picked >= 2:
                    break
                match = _first_section(article, pattern)
                if match is None:
                    continue
                section, section_path = match
                entries.append(
                    GoldenEntry(
                        question=template.format(title=article.title),
                        article=article.title,
                        path=article.path,
                        section=section,
                        section_path=section_path,
                        template=template,
                    )
                )
                picked += 1
            if picked == 0:
                missing.append(title)
    finally:
        service.close()
    # One question per article, alternating between the article's first and
    # second matching section, so the set is not dominated by one template.
    groups: dict[str, list[GoldenEntry]] = {}
    for entry in entries:
        groups.setdefault(entry.path, []).append(entry)
    selected = [
        group[index % len(group)]
        for index, group in enumerate(groups.values())
    ]
    if len(selected) > MAX_QUESTIONS:
        selected = selected[:MAX_QUESTIONS]
    elif len(selected) < 200:
        for index, group in enumerate(groups.values()):
            if len(selected) >= MAX_QUESTIONS:
                break
            if len(group) > 1:
                candidate = group[(index + 1) % len(group)]
                if candidate not in selected:
                    selected.append(candidate)
    entries = selected
    return {
        "generated": datetime.now(UTC).strftime("%Y-%m-%d"),
        "source": str(zim),
        "questions": [entry.__dict__ for entry in entries],
        "refusals": [{"question": question} for question in REFUSALS],
        "adversarial": ADVERSARIAL,
        "missing": missing,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--zim", type=Path, required=True)
    parser.add_argument("--json", type=Path, default=Path("bench/golden-questions.json"))
    args = parser.parse_args()
    payload = build(args.zim)
    args.json.parent.mkdir(parents=True, exist_ok=True)
    args.json.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
    print(f"questions: {len(payload['questions'])}")
    print(f"refusals:  {len(payload['refusals'])}")
    print(f"missing:   {len(payload['missing'])} (dropped)")
    print(f"wrote:     {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

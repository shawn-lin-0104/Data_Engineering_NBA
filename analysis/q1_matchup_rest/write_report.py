#!/usr/bin/env python3
"""Create the project-ready Q1 Word report from the analysis CSV outputs."""
from pathlib import Path
import json
import pandas as pd
from docx import Document
from docx.shared import Inches, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_CELL_VERTICAL_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

HERE=Path(__file__).parent
OUT=HERE/"outputs"
DOC=HERE/"Q1_matchup_pace_rest.docx"


def shade(cell, fill="DCE6F1"):
    tcPr=cell._tc.get_or_add_tcPr(); shd=OxmlElement("w:shd"); shd.set(qn("w:fill"),fill); tcPr.append(shd)


def hyperlink(paragraph, text, url):
    part=paragraph.part; rid=part.relate_to(url,"http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink",is_external=True)
    link=OxmlElement("w:hyperlink"); link.set(qn("r:id"),rid)
    run=OxmlElement("w:r"); props=OxmlElement("w:rPr"); color=OxmlElement("w:color"); color.set(qn("w:val"),"0563C1"); props.append(color); under=OxmlElement("w:u"); under.set(qn("w:val"),"single"); props.append(under); run.append(props)
    t=OxmlElement("w:t"); t.text=text; run.append(t); link.append(run); paragraph._p.append(link)


def fmt(x): return f"{x:.2f}"

def add_table(doc, rows, caption):
    p=doc.add_paragraph(); p.paragraph_format.space_before=Pt(6); p.paragraph_format.space_after=Pt(4)
    r=p.add_run(caption); r.bold=True; r.font.size=Pt(10)
    table=doc.add_table(rows=1,cols=4); table.alignment=WD_TABLE_ALIGNMENT.CENTER; table.style="Table Grid"; table.autofit=False
    widths=[Inches(2.12),Inches(1.08),Inches(1.10),Inches(2.20)]
    labels=["Situation","Player-games","Mean FPTS","Mean change vs prior average (95% CI)"]
    for i,(c,label) in enumerate(zip(table.rows[0].cells,labels)):
        c.width=widths[i]; shade(c); c.vertical_alignment=WD_CELL_VERTICAL_ALIGNMENT.CENTER
        p=c.paragraphs[0]; p.paragraph_format.space_after=Pt(0); r=p.add_run(label); r.bold=True; r.font.size=Pt(8.5)
    table.rows[0]._tr.get_or_add_trPr().append(OxmlElement("w:tblHeader"))
    for _, row in rows.iterrows():
        cells=table.add_row().cells
        vals=[row["group"],f"{int(row.player_games):,}",fmt(row.mean_fantasy_points),f"{fmt(row.mean_delta_vs_prior_fpts)} ({fmt(row.ci95_low)}, {fmt(row.ci95_high)})"]
        for i,(cell,val) in enumerate(zip(cells,vals)):
            cell.width=widths[i]; cell.vertical_alignment=WD_CELL_VERTICAL_ALIGNMENT.CENTER
            p=cell.paragraphs[0]; p.paragraph_format.space_after=Pt(0); r=p.add_run(val); r.font.size=Pt(8.5)
            if i in (1,2,3): p.alignment=WD_ALIGN_PARAGRAPH.RIGHT
    return table


def main():
    overview=json.loads((OUT/"q1_sample_overview.json").read_text())
    summary=pd.read_csv(OUT/"q1_context_summary.csv")
    model=pd.read_csv(OUT/"q1_adjusted_associations.csv")
    avail=pd.read_csv(OUT/"q1_availability_check.csv")
    doc=Document()
    section=doc.sections[0]; section.top_margin=Inches(.72); section.bottom_margin=Inches(.72); section.left_margin=Inches(.78); section.right_margin=Inches(.78)
    for stylename in ["Normal","Title","Heading 1","Heading 2"]:
        st=doc.styles[stylename]; st.font.name="Times New Roman"; st._element.rPr.rFonts.set(qn("w:eastAsia"),"Times New Roman")
    normal=doc.styles["Normal"]; normal.font.size=Pt(10.5); normal.paragraph_format.space_after=Pt(5); normal.paragraph_format.line_spacing=1.05
    title=doc.styles["Title"]; title.font.size=Pt(18); title.font.bold=True; title.font.color.rgb=RGBColor(0,0,0); title.paragraph_format.space_after=Pt(3)
    for border in title.element.xpath("./w:pPr/w:pBdr/w:bottom"):
        border.set(qn("w:val"),"nil")
    for s in ["Heading 1","Heading 2"]:
        doc.styles[s].font.color.rgb=RGBColor(0,0,0); doc.styles[s].font.bold=True
    doc.styles["Heading 1"].font.size=Pt(14); doc.styles["Heading 1"].paragraph_format.space_before=Pt(9); doc.styles["Heading 1"].paragraph_format.space_after=Pt(4)
    doc.styles["Heading 2"].font.size=Pt(11); doc.styles["Heading 2"].paragraph_format.space_before=Pt(6); doc.styles["Heading 2"].paragraph_format.space_after=Pt(3)

    p=doc.add_paragraph(style="Title"); p.add_run("How Matchup, Pace, and Rest Relate to Fantasy Output")
    p=doc.add_paragraph(); p.paragraph_format.space_after=Pt(8); r=p.add_run("Q1 analysis | Team 1, Section A2 | 2025-26 and 2026-27 through November 20, 2026"); r.italic=True; r.font.size=Pt(9)
    doc.add_heading("Answer",level=1)
    p=doc.add_paragraph()
    p.add_run("In 26,761 played player-games from 589 players, fantasy output was higher against weaker defenses and faster-paced opponents: the weakest-defense quintile ran about ").bold=False
    p.add_run("2.34 fantasy points above the player's prior average").bold=True
    p.add_run(" versus ")
    p.add_run("0.14 points below it against the toughest defenses").bold=True
    p.add_run("; the fastest-pace quintile was about ")
    p.add_run("2.30 points above prior average").bold=True
    p.add_run(" versus ")
    p.add_run("0.29 points below it in the slowest quintile").bold=True
    p.add_run(". We found no reliable fatigue penalty for back-to-backs in this dataset; the observed association is not causal and should be treated as a modest context adjustment, not a guarantee.")

    doc.add_heading("Method and data",level=1)
    p=doc.add_paragraph(); p.add_run("Source. "); p.add_run("We analyzed the team's frozen ")
    hyperlink(p,"Kaggle NBA data snapshot","https://github.com/shawn-lin-0104/Data_Engineering_NBA/releases/tag/kaggle-snapshot-2026-11-23")
    p.add_run(" (player box scores and team game statistics), covering the 2025-26 regular season and 2026-27 through November 20, 2026. The sample contains 38,857 regular-season player-game rows across 1,465 games, including 7,033 DNP rows; the main performance analysis excludes DNPs.")
    p=doc.add_paragraph(); p.add_run("Outcome. "); p.add_run("Fantasy points follow the team's ESPN formula: PTS + 3PM + 2×FGM − FGA + FTM − FTA + REB + 2×AST + 4×STL + 4×BLK − 2×TOV. We compare each player's score with that player's own average from earlier played games, requiring at least five prior games. This reduces differences caused by player skill and role.")
    p=doc.add_paragraph(); p.add_run("Pregame features. "); p.add_run("For each game, opponent defensive rating and pace are averages from that opponent's completed earlier games only. Rest is the number of full days since the player's team's previous game; zero days means a back-to-back. Defense and pace are split into quintiles within each season. Repeated player observations are clustered by player for 95% confidence intervals.")

    doc.add_heading("Results",level=1)
    doc.add_paragraph("Tables report the average player's fantasy score and the average difference from that player's prior season-to-date average. Positive changes mean above-baseline output. Quintile 1 is the toughest defense or slowest pace; quintile 5 is the weakest defense or fastest pace.")
    add_table(doc,summary[summary.factor=="opponent_defense"],"Table 1. Fantasy output by opponent defense quintile")
    add_table(doc,summary[summary.factor=="opponent_pace"],"Table 2. Fantasy output by opponent pace quintile")
    add_table(doc,summary[summary.factor=="rest"],"Table 3. Fantasy output by rest before the game")
    doc.add_paragraph("The defense gap between the weakest and toughest quintiles is 2.48 fantasy points per played game; the 95% player-clustered intervals are 1.93 to 2.74 for the weakest group and −0.55 to 0.27 for the toughest. The fastest-versus-slowest pace gap is 2.58 points; the respective intervals are 1.89 to 2.70 and −0.69 to 0.11.")

    doc.add_heading("Adjusted within-player associations",level=1)
    doc.add_paragraph("A player fixed-effects model compares the same player's games while adjusting defense, pace, rest days, back-to-back status, and season. With other included factors held constant, a 1-point increase in the opponent's defensive rating (a weaker defense) is associated with +0.23 fantasy points (95% CI 0.19 to 0.27); five additional opponent-pace possessions per 48 minutes are associated with +2.09 points (95% CI 1.70 to 2.47). Each additional rest day is associated with −0.06 points (95% CI −0.23 to 0.12), which is indistinguishable from zero. The back-to-back coefficient is +0.64 points (95% CI 0.16 to 1.12), so this sample does not support the common assumption that B2Bs necessarily reduce output. These positive B2B estimates may reflect who plays and game context; they do not show that playing on no rest improves performance.")

    b2b=avail[avail.rest_bucket.str.startswith("Back-to-back")].iloc[0]
    one=avail[avail.rest_bucket=="1 rest day"].iloc[0]
    doc.add_paragraph(f"Availability check: including DNPs as zero, the DNP rate was {b2b.dnp_rate_pct:.1f}% on back-to-backs and {one.dnp_rate_pct:.1f}% after one rest day; mean fantasy points were {b2b.mean_fpts_including_dnp:.2f} and {one.mean_fpts_including_dnp:.2f}, respectively. This small difference reinforces that availability and on-court production should be modeled separately.")

    doc.add_heading("Interpretation and limitations",level=1)
    doc.add_paragraph("The strongest signals in this historical sample are opponent pace and defensive strength. Rest days showed little independent relationship to above-baseline output, and the raw back-to-back comparison should not be read as a benefit. These are observational patterns: team quality, player role, minutes, travel, injuries, and lineup decisions may affect both context and fantasy output. Injury reports cover only a short window, so this analysis does not estimate full-season injury effects. The report uses the team's archived snapshot through November 20, 2026; newer data may change the estimates.")

    doc.add_heading("Reproduction",level=1)
    doc.add_paragraph("Analysis code: analysis/q1_matchup_rest/analyze_q1.py. Run it against the extracted snapshot folder, then run analysis/q1_matchup_rest/write_report.py. The CSV summaries and sample metadata are saved in analysis/q1_matchup_rest/outputs/.")
    # Apply the requested document font directly so theme fonts cannot override it.
    for paragraph in doc.paragraphs:
        for run in paragraph.runs:
            run.font.name="Times New Roman"
            run._element.get_or_add_rPr().rFonts.set(qn("w:ascii"),"Times New Roman")
            run._element.get_or_add_rPr().rFonts.set(qn("w:hAnsi"),"Times New Roman")
            run._element.get_or_add_rPr().rFonts.set(qn("w:eastAsia"),"Times New Roman")
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                for paragraph in cell.paragraphs:
                    for run in paragraph.runs:
                        run.font.name="Times New Roman"
                        run._element.get_or_add_rPr().rFonts.set(qn("w:ascii"),"Times New Roman")
                        run._element.get_or_add_rPr().rFonts.set(qn("w:hAnsi"),"Times New Roman")
                        run._element.get_or_add_rPr().rFonts.set(qn("w:eastAsia"),"Times New Roman")
    doc.core_properties.title="Q1: Matchup, Pace, and Rest in Fantasy Basketball"
    doc.core_properties.subject="Team 1, 95-815 Data Engineering Project"
    doc.save(DOC)
    print(DOC)

if __name__=="__main__": main()

#!/usr/bin/env python3
"""Create the report-ready Q1 evidence figure from q1_context_summary.csv."""
from pathlib import Path
import pandas as pd
import matplotlib.pyplot as plt
from matplotlib.gridspec import GridSpec

HERE = Path(__file__).parent
OUT = HERE / "outputs"
SUMMARY = pd.read_csv(OUT / "q1_context_summary.csv")

rows = [
    ("OPPONENT DEFENSE", "Toughest defense", "Q1 toughest", "#315A8A"),
    ("OPPONENT DEFENSE", "Weakest defense", "Q5 weakest", "#315A8A"),
    ("OPPONENT PACE", "Slowest pace", "Q1 slowest", "#178A86"),
    ("OPPONENT PACE", "Fastest pace", "Q5 fastest", "#178A86"),
    ("REST", "Back-to-back", "Back-to-back (0 days)", "#C66A3D"),
    ("REST", "One rest day", "1 rest day", "#C66A3D"),
]
items=[]
for section,label,key,color in rows:
    r=SUMMARY.loc[SUMMARY.group.eq(key)]
    if len(r)!=1:
        raise ValueError(f"Expected one summary row for {key}")
    r=r.iloc[0]
    items.append({"section":section,"label":label,"n":int(r.player_games),"mean":float(r.mean_fantasy_points),"delta":float(r.mean_delta_vs_prior_fpts),"low":float(r.ci95_low),"high":float(r.ci95_high),"color":color})

plt.rcParams.update({"font.family":"DejaVu Sans", "font.size":8.5, "axes.edgecolor":"#D7DEE7", "axes.labelcolor":"#29394A", "text.color":"#16283B"})
fig=plt.figure(figsize=(7.2,4.7),facecolor="#FBFCFE")
gs=GridSpec(1,3,figure=fig,width_ratios=[2.05,3.15,1.75],left=.045,right=.985,top=.79,bottom=.19,wspace=.04)
ax_labels=fig.add_subplot(gs[0,0]); ax_plot=fig.add_subplot(gs[0,1]); ax_vals=fig.add_subplot(gs[0,2])
for ax in (ax_labels,ax_plot,ax_vals):
    ax.set_facecolor("#FBFCFE")
    ax.set_ylim(.2,9.2)
    ax.set_yticks([])
    for spine in ax.spines.values(): spine.set_visible(False)
    ax.tick_params(left=False,bottom=False,labelbottom=False)

fig.text(.045,.95,"Fantasy output by game context",fontsize=12.5,fontweight="bold",color="#152A40",ha="left")
fig.text(.045,.895,"Change from player's prior average; dot = mean, whisker = 95% player-clustered CI",fontsize=8,color="#5B6B7A",ha="left")
y_positions=[8,7,5,4,2,1]
group_headers=[("OPPONENT DEFENSE",8.65,"#315A8A"),("OPPONENT PACE",5.65,"#178A86"),("REST",2.65,"#C66A3D")]
ax_labels.set_xlim(0,1)
for title,y,color in group_headers:
    ax_labels.text(0,y,title,ha="left",va="center",fontsize=7.1,fontweight="bold",color=color)
for item,y in zip(items,y_positions):
    ax_labels.scatter(.025,y,s=22,color=item["color"],zorder=3)
    ax_labels.text(.09,y,item["label"],ha="left",va="center",fontsize=8,color="#23374A")

ax_plot.set_xlim(-.9,3.15)
ax_plot.axvline(0,color="#7A8793",lw=.9,zorder=1)
ax_plot.set_xticks([-0.5,0,0.5,1,1.5,2,2.5,3])
ax_plot.set_xlabel("Fantasy points vs. prior average",fontsize=7.5,labelpad=5)
ax_plot.grid(axis="x",color="#E5EAF0",linewidth=.65)
ax_plot.set_axisbelow(True)
ax_plot.spines["bottom"].set_visible(True)
ax_plot.spines["bottom"].set_color("#C7D0D9")
ax_plot.tick_params(axis="x",labelsize=7,colors="#687887",length=0,pad=3)
for item,y in zip(items,y_positions):
    ax_plot.errorbar(item["delta"],y,xerr=[[item["delta"]-item["low"]],[item["high"]-item["delta"]]],fmt="o",markersize=4.5,color=item["color"],ecolor=item["color"],elinewidth=1.5,capsize=2.7,capthick=1.2,zorder=4)

ax_vals.set_xlim(0,1)
ax_vals.text(.02,.965,"N",transform=ax_vals.transAxes,ha="left",va="center",fontsize=7.2,fontweight="bold",color="#667788")
ax_vals.text(.52,.965,"MEAN FPTS",transform=ax_vals.transAxes,ha="left",va="center",fontsize=7.2,fontweight="bold",color="#667788")
for item,y in zip(items,y_positions):
    ax_vals.text(.02,y,f"{item['n']:,}",ha="left",va="center",fontsize=7.8,color="#34495B")
    ax_vals.text(.52,y,f"{item['mean']:.2f}",ha="left",va="center",fontsize=7.8,color="#34495B")

for y in (6,3):
    for ax in (ax_labels,ax_plot,ax_vals):
        ax.axhline(y,color="#E8EDF2",lw=.65,zorder=0)
fig.text(.045,.055,"Played games only; at least 5 prior games. Zero rest days = back-to-back. Associations are not causal.",fontsize=7,color="#647483",ha="left")
fig.savefig(OUT/"q1_evidence.png",dpi=300,bbox_inches="tight",facecolor=fig.get_facecolor())
print(OUT/"q1_evidence.png")

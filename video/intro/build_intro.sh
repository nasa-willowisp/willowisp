#!/bin/zsh
# Intro (option A v4): Linenger quote over 1997 fire-damage footage, problem statement typed as an overlay,
# whip transition into the Mir fly-in render. Needs zsh (float maths), ffmpeg, and Python with numpy + Pillow.
#   intro/build_intro.sh footage  -> text types over the VHS footage while Linenger speaks (~7.5 s)
#   intro/build_intro.sh render   -> voice + footage, whip, text types over the Mir zoom-in (render sped up 1.6x)
set -e; zmodload zsh/mathfunc
MODE=${1:-footage}
VIDEO=${0:A:h:h}; I=$VIDEO; W=$VIDEO/out/work_intro_$MODE; mkdir -p $W
PY=${PY:-python3}
R=$VIDEO/sources/footage/retro_space_hd_remaster.mp4
REN=$VIDEO/out/mir_fire_flyin_notitle_1920x1080.mp4
TC(){ $PY $VIDEO/intro/textcard.py "$@"; }
TC $W/sub1.png "I did not expect smoke to spread so quickly" --size 44 --pos lower-third --box
TC $W/sub2.png "...maybe ten times faster." --size 44 --pos lower-third --box
TC $W/cred.png "Footage: NASA / RSC Energia, 1997" --size 22 --pos lower-left --color '#c8c8c8'
if [[ $MODE == footage ]]; then
  S1=1.3; S2=1.3; S3=2.6; X=5.6; RD=1.9; SPD=1.0; TXT0=0.9; TDUR=4.7
else
  S1=1.3; S2=1.2; S3=1.65; X=4.45; RD=5.15; SPD=1.6; TXT0=$(( X + 0.35 )); TDUR=$(( RD - 0.35 ))
fi
DUR=$(( X + RD )); ARCH=$(( 0.45 + S1 + S2 + S3 ))
rm -rf $W/txt; $PY $VIDEO/intro/typed_card.py $W/txt $TDUR overlay
ms(){ echo $(( int($1*1000) )); }
ffmpeg -v error -y \
  -ss 25.0 -t 2 -i $R  -ss 42.0 -t 2 -i $R  -ss 45.5 -t 3 -i $R  -t 10 -i $REN \
  -loop 1 -t $DUR -i $W/sub1.png -loop 1 -t $DUR -i $W/sub2.png -loop 1 -t $DUR -i $W/cred.png \
  -ss 0 -t 9 -i $R \
  -f lavfi -t 0.45 -i color=black:s=1920x1080:r=30 \
  -framerate 30 -i $W/txt/f%04d.png -i $W/txt/typed.wav \
  -f lavfi -t 1.2 -i "anoisesrc=color=pink:amplitude=0.5,highpass=f=800,volume=0.35" \
  -f lavfi -t 1.4 -i "sine=f=48:sample_rate=48000,volume=1.6" \
  -filter_complex "
  [8:v]format=yuv420p,setsar=1[blk];
  [0:v]crop=826:458:12:162,scale=1920:1080,setsar=1,fps=30,format=yuv420p,trim=duration=$S1,setpts=PTS-STARTPTS[a];
  [1:v]crop=1190:696:46:16,scale=1920:1080,setsar=1,fps=30,format=yuv420p,trim=duration=$S2,setpts=PTS-STARTPTS[b];
  [2:v]crop=1190:696:46:16,scale=1920:1080,setsar=1,fps=30,format=yuv420p,trim=duration=$S3,setpts=PTS-STARTPTS[c];
  [blk][a][b][c]concat=n=4:v=1:a=0,eq=contrast=1.08:saturation=0.85,vignette=PI/5[arch0];
  [arch0][6:v]overlay=0:0:enable='between(t,0.45,$(( X - 0.1 )))'[o0];
  [o0][4:v]overlay=0:0:enable='between(t,0.0,3.3)'[o1];
  [o1][5:v]overlay=0:0:enable='between(t,3.3,4.6)',gblur=sigma=18:enable='gte(t,$(( X - 0.2 )))',fps=30,settb=1/30[arch];
  [3:v]setpts=PTS/$SPD,fps=30,format=yuv420p,setsar=1,trim=duration=$(( RD + 0.4 )),setpts=PTS-STARTPTS,gblur=sigma=18:enable='lte(t,0.25)',settb=1/30[ren];
  [arch][ren]xfade=transition=slideleft:duration=0.4:offset=${X}[cat];
  [9:v]format=rgba,setpts=PTS+$TXT0/TB[tx];
  [cat][tx]overlay=0:0:eof_action=pass,trim=duration=$DUR,format=yuv420p[outv];
  [7:a]atrim=0.05:3.30,asetpts=PTS-STARTPTS,afade=t=in:d=0.03,afade=t=out:st=3.17:d=0.08[s1];
  [7:a]atrim=6.72:8.08,asetpts=PTS-STARTPTS,afade=t=in:d=0.04,afade=t=out:st=1.28:d=0.08,adelay=3300|3300[s2];
  [s1][s2]amix=inputs=2:normalize=0,apad=whole_dur=$DUR,atrim=0:$DUR,loudnorm=I=-16:TP=-1.5:LRA=7,aformat=sample_rates=48000:channel_layouts=stereo[v];
  [10:a]aformat=sample_rates=48000:channel_layouts=stereo,volume=1.2,adelay=$(ms $TXT0)|$(ms $TXT0)[ty];
  [11:a]afade=t=in:d=0.9:curve=exp,afade=t=out:st=0.9:d=0.3,adelay=$(ms $(( X - 0.9 )))|$(ms $(( X - 0.9 ))),aformat=sample_rates=48000:channel_layouts=stereo[riser];
  [12:a]afade=t=out:st=0.05:d=1.3,adelay=$(ms $X)|$(ms $X),aformat=sample_rates=48000:channel_layouts=stereo[boom];
  [v][ty][riser][boom]amix=inputs=4:normalize=0:duration=first,atrim=0:$DUR,afade=t=out:st=$(( DUR - 0.5 )):d=0.5[outa]" \
  -map "[outv]" -map "[outa]" -r 30 -c:v libx264 -pix_fmt yuv420p -crf 18 -c:a aac -b:a 192k -ar 48000 -movflags +faststart $VIDEO/out/intro_$MODE.mp4 </dev/null
rm -rf $W/txt
D=$(ffprobe -v error -show_entries format=duration -of csv=p=0 $VIDEO/out/intro_$MODE.mp4); echo "$MODE $D s"
ffmpeg -v error -y -i $VIDEO/out/intro_$MODE.mp4 -vf "fps=16/$D,scale=480:-2,tile=4x4" -frames:v 1 $VIDEO/out/intro_${MODE}_sheet.png </dev/null

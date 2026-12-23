# Kimi DST Skin — 6 张母表 2 图生图 Prompt 手册（v2.1 标准）

> **操作铁律**
> 1. **每张母表独立开一个空白新对话**（无论是内置 `image-generator` 还是网页端）。
> 2. **严格只传 2 张输入图**：`IMAGE 1` = `skins/kimi/work/sheet*_*.png` 绿幕模板，`IMAGE 2` = 下表指定的干净分拆参考图 `skins/kimi/reference/kimi_ref_*.png`。
> 3. 下载或生成 `.jpg` / `.webp` / `.png` 后统一保存到 `skins/kimi/work/sheet{1..6}_ai.png`。
>
> **Kimi 核心特征（来自 `assets/kimi-1.png`）**
> - 发色：银白底色 `#F2F0FA` + 淡紫渐变发尾 `#C4C2EA` + 月光银 `#DCE4F2` 柔影，统一采用深星夜紫灰描边 `#3A3D5C`（切勿使用纯浅灰描边，防止 `#00FF00` 抠图沾染绿晕）
> - 瞳色：柔和紫罗兰 `#7C73B0`（双瞳对称，无异色瞳）
> - 肤色：`#F9F2F1`（极白皙暖粉）+ 细紫灰肤色线稿 `#3A3D5C`
> - 签名头饰：白色蕾丝女仆发箍 + 黑色三棱镜 + 暗面弯月 + 彩虹折射光束 + 深蓝 `K` 字垂带（正视位于画面右侧，侧视/背视位于后脑左侧）
> - 无尾 & 零小K：方案 A 不保留悬浮小K 与尾巴，Sheet 1 第 4/8 格直接出 `cheeks:0` / `cheeks:1`

---

## 1. `sheet1_head_hair_tail`（`16:9`，配 `kimi_ref_sd.png`）

- 输入：`IMAGE 1` = `skins/kimi/work/sheet1_head_hair_tail.png` ｜ `IMAGE 2` = `skins/kimi/reference/kimi_ref_sd.png`

```text
Task: Redraw all 8 sprite cells in IMAGE 1's 4x2 DST template grid into the chibi character "Kimi" from IMAGE 2, strictly matching the SD Q-chibi proportions and official color palette.

STRICT LAYOUT & CHROMA-KEY RULES:
- Preserve the exact 4x2 grid (top row: headbase:0, headbase:1, headbase:2, cheeks:0; bottom row: hairpigtails:0, hairpigtails:1, hair:2, cheeks:1). Keep black borders, dark top header strips with white labels, and PURE SOLID #00FF00 neon green background inside every cell.
- Crisp uniform dark purple-navy #3A3D5C anime cel-shaded outlines around pale silver hair and skin (critical for clean green-screen keying), zero drop shadows, zero outer glow, zero gradients on #00FF00, zero pixel-art jaggedness.
- Leave 12-18% clean #00FF00 green padding around every sprite—NO part may touch borders.
- STRICTLY NO floating blue orb character anywhere in any cell.

CHARACTER HAIR, SKIN & HEADPIECE PALETTE (Kimi):
- Hair colors: Silver-white #F2F0FA top/crown fading smoothly to pale lavender-purple #C4C2EA wavy curl tips with soft #DCE4F2 moonlight silver cel shading.
- Signature head features: White ruffled lace maid headband across top of head; on ONE side ONLY (viewer's RIGHT in headbase:0, LEFT nape/back in headbase:1 facing right, and viewer's LEFT in headbase:2 back view) sits the signature black dark-moon crescent + black triangle prism + subtle tiny rainbow prism beam + navy ribbon with tiny white "K".
- Face & cheek skin tone: Ultra-fair #F9F2F1 with thin crisp #3A3D5C warm dark outlines.

PER-CELL RULES:
1. headbase:0 (front), headbase:1 (side), headbase:2 (back):
   - Rounded Q-chibi BLANK head shell ONLY (NO eyes, NO brows, NO mouth; ultra-soft pale cheek blush only if matching IMAGE 2). Clean matte anime cel-shading matching IMAGE 2.
   - FLOATING SHORT-BOB-LENGTH HEADS ONLY (long waist-length flowing curls go separately in the hair cells below!).
   - headbase:0 (front): 100% pure #00FF00 green space IMMEDIATELY underneath the curved chin outline—ZERO back-hair fill behind neck/chin.
   - headbase:1 (side): STRICTLY FACING RIGHT (chin/nose point RIGHT; dark-moon prism + rainbow + K ribbon headpiece sit on the LEFT nape side).
   - headbase:2 (back): Full matte cel-shaded silver-white bob-cap head with white lace maid headband and left-side black prism/bow silhouette, cleanly tapered bob tips.
2. cheeks:0 (top-right cell, left puffed eating cheek) & cheeks:1 (bottom-right cell, right puffed eating cheek):
   - ONLY ONE plump rounded open-C hamster-like puffed cheek pouch per cell for eating/blowdart animations (mirror of each other: cheeks:0 has outer C-arc outline on LEFT, open unlined edge on RIGHT; cheeks:1 has outer C-arc outline on RIGHT, open unlined edge on LEFT).
   - STRICTLY NO eyes, NO nose, NO mouth, NO hair, NO full head.
   - COLOR MATCH TO headbase:0: Over 90% MUST be exact pure skin #F9F2F1 with ONLY a tiny ultra-soft smoothly diffused blush glow in the center—NO hard pink rings. Thin crisp #3A3D5C outline matching headbase:0 chin stroke weight ONLY along TOP, OUTER side, and BOTTOM.
3. hairpigtails:0 (SINGLE LEFT LOCK), hairpigtails:1 (SINGLE RIGHT LOCK), hair:2 (UNIFIED BACK CURTAIN):
   - ISOLATED voluminous curly silver-white to pale lavender (#F2F0FA -> #C4C2EA) long hair ONLY (NO head, NO headpiece, NO torso) with soft un-outlined top roots so they tuck cleanly under the head.
   - hairpigtails:0 (row2 col1): STRICTLY ONE SINGLE LEFT-SIDE hanging curly lock ONLY (narrower than tall, w < h, sweeping gently to bottom-left). DO NOT draw both left and right curtains in this cell!
   - hairpigtails:1 (row2 col2): STRICTLY ONE SINGLE RIGHT-SIDE hanging curly lock ONLY (narrower than tall, w < h, mirror of hairpigtails:0 sweeping gently to bottom-right). DO NOT draw both sides!
   - hair:2 (row2 col3): single continuous unified wide fluffy wavy silver-lavender back hair curtain matching IMAGE 1's wide silhouette (ONLY for back view—NOT split into separate twin pigtails).
```

---

## 2. `sheet2_faces_core`（`4:3`，配 `kimi_ref_expressions.png`）

- 输入：`IMAGE 1` = `skins/kimi/work/sheet2_faces_core.png` ｜ `IMAGE 2` = `skins/kimi/reference/kimi_ref_expressions.png`

```text
Task: Redraw all 12 labeled facial expression cells in IMAGE 1's 4x3 DST template grid into the anime chibi expressions of "Kimi" from IMAGE 2.

STRICT FLOATING-DECAL & CHROMA-KEY RULES:
- Preserve exact 4x3 grid (row 1: face:0, face:2, face:4, face:6; row 2: face:11, face:12, face:13, face:15; row 3: face:21, face:23, face:25, face:31), black borders, dark header bars with white labels, and PURE SOLID #00FF00 neon green background.
- ZERO SKIN PIXELS: Every cell MUST be transparent floating facial decals on #00FF00 green—ZERO skin fill, ZERO face oval, ZERO chin outline, ZERO silver hair bangs, NO dark grey eye bags, NO pixel-art jaggedness.
- CRITICAL EYE & MOUTH CLARITY RULE:
  * Soft violet-purple anime eyes #7C73B0 with crisp dark #292D50 upper lashes and silver-lavender brows.
  * For face:0, face:4, and face:6, draw the small mouth stroke with CLEAR MEDIUM THICKNESS and dark navy-purple ink #3A3D5C (do NOT draw hair-thin faint 1px ticks or broken gaps—mouths must stay clearly visible when scaled down in DST).

PER-CELL SPECIFICATIONS:
- face:0 (row1 col1): Front calm gentle smile (open violet eyes, tiny dot nose, clear medium-weight gentle dark smile curve).
- face:2 (row1 col2): Front COMPLETELY CLOSED eyes (smooth downward-curved lashes, worried gentle brows, small mouth; ZERO pupils).
- face:4 (row1 col3): Side-view default open eye STRICTLY FACING RIGHT (ONLY ONE violet eye, one brow, small anime nose & clear medium-weight small smile on the right—NO second eye).
- face:6 (row1 col4): Side-view COMPLETELY CLOSED SINGLE EYE STRICTLY FACING RIGHT (ONLY ONE smooth closed lash curve + delicate profile nose tick & clear dark small flat/smile mouth—NO second eye).
- face:11 (row2 col1): Front peaceful sleeping closed eyes + gentle closed smile.
- face:12 (row2 col2): Front flustered/panicked wide eyes with shrunk pupils glancing slightly DOWN-RIGHT, worried angled brows, wavy anxious mouth.
- face:13 (row2 col3): Front dizzy / KO X_X eyes + small wavy mouth.
- face:15 (row2 col4): Front ecstatic laughing ^_^ closed smiling eyes + happy open laughing mouth.
- face:21 (row3 col1): Front grumpy/serious narrowed violet eyes + angled brows + small frown mouth (NO dark eye bags).
- face:23 (row3 col2): Front big sleepy yawn (tightly closed dry eyes with ZERO tears + wide oval yawning mouth).
- face:25 (row3 col3): Front frustrated shouting (tightly squeezed >_< closed eyes with ZERO tears + wide open shouting mouth).
- face:31 (row3 col4): Front stunned / blank dazed stare (shrunk highlight-less dull violet irises, flat brows, tiny flat mouth—ZERO grey under-eye circles).
```

---

## 3. `sheet3_body_skirt`（`4:3`，配 `kimi_ref_normal.png`）

- 输入：`IMAGE 1` = `skins/kimi/work/sheet3_body_skirt.png` ｜ `IMAGE 2` = `skins/kimi/reference/kimi_ref_normal.png`

```text
Task: Redraw every populated sprite cell in IMAGE 1's 5x4 DST body/skirt template grid (keep the 3 solid black empty cells untouched!) into the outfit of "Kimi" from IMAGE 2.

STRICT LAYOUT & CHROMA-KEY RULES:
- Preserve exact 5x4 grid, black borders, dark label headers, solid black empty cells, and pure solid #00FF00 green background. Smooth #292D50 / #3A3D5C anime cel-shaded linework.
- Every torso cell contains ONLY the isolated SLEEVELESS bodice (NO head, NO arms/sleeves, NO hands, NO legs, NO flute, NO floating blue orb).

OUTFIT & ALIGNMENT RULES:
- Torso outfit (from IMAGE 2): Starry deep-navy #292D50 fitted maid/prism bodice with ruffled white lace collar/bib, crisp #151724 dark ribbon bow at the collar, white criss-cross corset/button placket down front, and neat navy back on torso:6.
- torso:0 (front), torso:6 (back), torso:1, 2, 4, 5, 7, 8, 9: Isolated SLEEVELESS bodice strictly matching the lean/twist/top-down angle of each vanilla cell in IMAGE 1.
- torso:3 (SLIM SIDE BODICE — FACING RIGHT): Narrow upright right-facing sleeveless bodice matching IMAGE 1's slim silhouette ONLY (white ruffled front bib on RIGHT, clean starry navy back on LEFT). NO sleeves, NO cape flare, NO flute.
- torso_pelvis:0, 3, 6, 9: Compact narrow starry-navy waist/belt connector matching skirt waist width; torso_pelvis:3 MUST be a slim narrow solid starry-navy trapezoid with crisp outline so it tucks cleanly inside skirt:0 and skirt:3.
- Skirt outfit (from IMAGE 2): Layered starry-navy #292D50 outer overskirt with tiny gold/silver star motifs + translucent-looking pale lavender #C4C2EA musical-staff/note panel + crisp white #F2F0FA pleated petticoat underskirt with lace hem (OMIT the waist flute completely so it never clips legs during runs!). Include the tiny hanging silver "K" charm detail neatly tucked on skirt:0 front ONLY.
- skirt:0 (front/side stand), skirt:1 (back stand, NO tail, NO flute), skirt:2 (running flared skirt sweeping toward top-right, NO tail, NO flute).
```

---

## 4. `sheet4_limbs`（`1:1`，配 `kimi_ref_normal.png`）

- 输入：`IMAGE 1` = `skins/kimi/work/sheet4_limbs.png` ｜ `IMAGE 2` = `skins/kimi/reference/kimi_ref_normal.png`

```text
Task: Redraw all 25 limb sprite cells in IMAGE 1's 5x5 DST template grid into the bolero sleeves, white blouse sleeves, legs/socks, and Mary Jane shoes of "Kimi" from IMAGE 2.

STRICT LAYOUT & CHROMA-KEY RULES:
- Preserve exact 5x5 grid, black borders, dark label headers, and pure #00FF00 green background.
- Match the EXACT length, thickness, joint angle, and left/right orientation of every vanilla piece in IMAGE 1. ZERO X-ray bones on this sheet—ALL 25 cells are normal colored limbs!

LIMB DESIGN (from IMAGE 2):
- arm_upper:0..4: Short starry deep-navy #292D50 capelet/bolero upper sleeves with subtle crescent/star accents & white inner trim matching Kimi's short shoulder capelet.
- arm_upper_skin:0, 1: Fair skin #F9F2F1 upper-arm under-sleeve joints matching vanilla angles/silhouettes cleanly.
- arm_lower:0, 1, 2, 5: Crisp white #F2F0FA puffy lantern forearm sleeves ending in dainty white ruffled lace wrist cuffs with pale moonlight shading #DCE4F2 and clean #3A3D5C outlines.
  * CRITICAL ORIENTATION CHECK: For arm_lower:2 (horizontal forearm), the ruffled lace wrist cuff MUST sit strictly at the LEFT end (elbow at RIGHT).
- leg:0..4, 6..8: Fair skin #F9F2F1 knees/thighs + opaque crisp white mid-calf socks with #DCE4F2 cel shadows (symmetric left/right—NO single-leg flute or strap).
- foot:0, 1, 3..6: Dark starry-navy/black #151724 Mary Jane shoes with white sock ankles and neat small dark ankle-strap bows matching IMAGE 1's foot orientations.
```

---

## 5. `sheet5_hands`（`1:1`，配 `kimi_ref_sd.png`）

- 输入：`IMAGE 1` = `skins/kimi/work/sheet5_hands.png` ｜ `IMAGE 2` = `skins/kimi/reference/kimi_ref_sd.png`

```text
Task: Redraw all 14 populated hand sprite cells in IMAGE 1's 4x4 DST template grid (keep the 2 solid black empty cells untouched!) into the cute anime chibi hands of "Kimi" from IMAGE 2.

STRICT LAYOUT & CHROMA-KEY RULES:
- Preserve exact 4x4 grid, black borders, dark headers with white labels, solid black empty cells, and pure solid #00FF00 green background.
- Ultra-fair skin #F9F2F1 with delicate dark purple-navy #3A3D5C outlines and subtle warm fingertip/knuckle shading.
- CRITICAL WRIST RULE: Draw ONLY the isolated hand ending cleanly at the wrist joint matching IMAGE 1—ZERO sleeves, ZERO lace cuffs, ZERO extra forearm/wrist stumps!
- Match the EXACT hand pose, rounded chibi fingers (4-5 fingers, never claws), and wrist attachment orientation of every cell in IMAGE 1:
  * hand:3 MUST be a PALM-FACING clenched fist (thumb tucked across curled fingertips facing viewer—NOT back of hand).
  * hand:13 MUST strictly match IMAGE 1's upside-down DST orientation: wrist stem at the TOP edge, thumb pointing LEFT, and 4 fingers splayed DOWNWARD/RIGHT (DO NOT flip hand:13 upright with fingers pointing up!).
  * hand:18 & hand:19: top-down grasping/petting fingertips matching IMAGE 1 cleanly.
```

---

## 6. `sheet6_xray`（`4:3`，配 `kimi_ref_sd.png`）

- 输入：`IMAGE 1` = `skins/kimi/work/sheet6_xray.png` ｜ `IMAGE 2` = `skins/kimi/reference/kimi_ref_sd.png`

```text
Task: Redraw all 16 populated X-ray skeleton sprite cells in IMAGE 1's 5x4 DST template grid (keep the 4 solid black empty cells untouched!) for "Kimi" from IMAGE 2.

STRICT X-RAY STYLE & CHROMA-KEY RULES:
- Preserve exact 5x4 grid, black borders, dark headers with white labels, solid black empty cells, and pure solid #00FF00 green background.
- STRICT COLOR LIMIT: ONLY PURE SOLID BLACK (#000000) silhouette filled with crisp PURE WHITE (#FFFFFF) cartoon skeleton bones/X-ray lines STRICTLY INSIDE the silhouette.
- ZERO colored pixels, ZERO rainbow colors, ZERO grey gradients, ZERO external VFX, ZERO lightning/sparks/aura outside the black silhouette on #00FF00.

PER-CELL SILHOUETTES:
- headbase:3: Kimi's exact chibi head silhouette (keeping ruffled maid headband, dark-moon triangle prism accessory silhouette, and clean short bob outline) in #000000 black + #FFFFFF skull/eye sockets/teeth inside.
- hairpigtails:3 & hairpigtails:4: SINGLE-SIDED narrow curved #000000 hair lock silhouettes matching IMAGE 1 (`hairpigtails:3` = LEFT side lock ONLY, `hairpigtails:4` = RIGHT side lock ONLY; w < h) + #FFFFFF curved X-ray highlight streaks strictly inside (NOT double-sided curtains or a full wig).
- torso:10, torso_pelvis:10, skirt:4: #000000 silhouettes matching Kimi's layered starry dress/bodice + #FFFFFF ribcage/spine, hip bone, and vertical skirt X-ray stripes.
- arm_upper:5, 6, arm_upper_skin:2, arm_lower:3, 4, hand:11, 12, leg:9, 10, foot:7: #000000 limb/hand/Mary Jane shoe silhouettes + corresponding #FFFFFF bones strictly inside.
```

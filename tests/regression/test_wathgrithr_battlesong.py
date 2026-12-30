"""Team contract and authoritative Lua behavior for Wigfrid's battle songs."""
import re
import shutil
import subprocess
import unittest
from pathlib import Path

from team_capabilities.execution import buddy_mod_primitives_spec as spec


SCRIPTS = Path(__file__).resolve().parents[2] / "Fern-DST/mods/team_capabilities/scripts"
AURA = "battlesong_durability"
TAUNT = "battlesong_instant_taunt"
REVIVE = "battlesong_instant_revive"
INSTANT = {TAUNT, "battlesong_instant_panic", REVIVE}
SONGS = INSTANT | {
    AURA, "battlesong_healthgain", "battlesong_sanitygain", "battlesong_sanityaura",
    "battlesong_fireresistance", "battlesong_lunaraligned", "battlesong_shadowaligned",
}
SKILLS = {
    "battlesong_lunaraligned": "wathgrithr_allegiance_lunar",
    "battlesong_shadowaligned": "wathgrithr_allegiance_shadow",
    REVIVE: "wathgrithr_songs_revivewarrior",
}


def snapshot(song, **stage):
    return dict(buddy=dict(prefab="wathgrithr", inventory={song: 1}),
                character_skills=dict(active=[]),
                wathgrithr_stage=dict({"inspiration": 25, "available_slots": 1, "active_songs": []}, **stage))


class BattleSongContractTests(unittest.TestCase):
    def check(self, prefab, obs, reason=""):
        result = spec.validate_nextgen_action(dict(type="use_inventory_item", prefab=prefab), obs=obs)
        self.assertEqual((result["ok"], result["reason"]), (not reason, reason), result)

    def test_exact_whitelist_and_skills(self):
        self.assertEqual(spec.WATHGRITHR_BATTLESONGS, SONGS)
        self.assertEqual(spec.WATHGRITHR_INSTANT_SONGS, INSTANT)
        self.assertEqual(spec.WATHGRITHR_SONG_SKILL_REQ, SKILLS)
        self.assertTrue(SONGS <= spec.SAFE_USE_ITEMS)
        for song in SONGS:
            with self.subTest(song=song):
                obs = snapshot(song, inspiration=30 if song in INSTANT else 25)
                if song in SKILLS:
                    self.check(song, obs, "skill_required")
                    obs["character_skills"]["active"].append(SKILLS[song])
                self.check(song, obs)
        for fake in ("battlesong_fake", "battlesong_container", TAUNT + "_mod"):
            self.check(fake, snapshot(fake), "not_in_use_whitelist")

    def test_character_swap_and_inventory(self):
        obs = snapshot(AURA)
        self.check(AURA, obs)
        for character in ("wendy", "wickerbottom"):
            obs["buddy"]["prefab"] = character
            self.check(AURA, obs, "wathgrithr_only")
        self.check(AURA, None, "wathgrithr_only")
        obs = snapshot(AURA)
        obs["inventory"] = obs["buddy"].pop("inventory")
        self.check(AURA, obs, "item_not_in_inventory")
        obs["buddy"]["inventory"] = {AURA: 0}
        self.check(AURA, obs, "item_not_in_inventory")

    def test_aura_and_instant_limits(self):
        self.check(AURA, snapshot(AURA, inspiration=5, available_slots=0), "inspiration_too_low")
        self.check(AURA, snapshot(AURA, active_songs=["battlesong_healthgain"]), "song_slots_full")
        self.check(AURA, snapshot(AURA, active_songs=[AURA]), "song_already_active")
        self.check(TAUNT, snapshot(TAUNT, inspiration=30, active_songs=[AURA]))
        row = dict(prefab=TAUNT, cooldown_ready=False, can_sing=False, reason="song_component_missing")
        self.check(TAUNT, snapshot(TAUNT, carried_songs=[row]), "song_on_cooldown")
        row["cooldown_ready"] = True
        self.check(TAUNT, snapshot(TAUNT, carried_songs=[row]), "song_component_missing")
        obs = snapshot(TAUNT, inspiration=5)
        self.check(TAUNT, obs, "inspiration_too_low")
        obs["character_skills"]["active"].append("wathgrithr_songs_instantsong_cd")
        self.check(TAUNT, obs)
        self.check(TAUNT, snapshot(TAUNT, inspiration=16.66))

    def test_books_and_kit(self):
        book = "book_horticulture"
        obs = snapshot(book)
        self.check(book, obs, "book_requires_wickerbottom")
        obs["buddy"].update(prefab="wickerbottom", sanity=180, sanity_max=200)
        self.check(book, obs)
        obs["buddy"]["sanity"] = 40
        self.check(book, obs, "book_sanity_too_low")
        self.check("sewing_kit", snapshot("sewing_kit"))
        self.check("sewing_kit", obs, "item_not_in_inventory")


class BattleSongLuaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = (SCRIPTS / "jev_companion_client.lua").read_text(encoding="utf-8")
        cls.apply_command = cls.client.split("function self:apply_command(command)", 1)[1].split("\n    end", 1)[0]
        cls.server = (SCRIPTS / "jev_companion_server.lua").read_text(encoding="utf-8")
        cls.primitives = (SCRIPTS / "jev_nextgen_primitives.lua").read_text(encoding="utf-8")
        cls.world = (SCRIPTS / "jev_companion_world.lua").read_text(encoding="utf-8")
        cls.actions = (SCRIPTS / "jev_companion_actions.lua").read_text(encoding="utf-8")

    def run_lua(self, code):
        code = f"local scripts = [[{SCRIPTS.as_posix()}/]]\n" + code
        try:
            from lupa.lua51 import LuaRuntime
        except ImportError:
            executable = shutil.which("lua") or shutil.which("luajit") or shutil.which("lua5.1")
            if not executable:
                self.skipTest("requires lupa.lua51, lua or luajit")
            result = subprocess.run([executable, "-"], input=code, encoding="utf-8",
                                    capture_output=True, timeout=15)
            self.assertEqual(result.returncode, 0, result.stderr)
        else:
            LuaRuntime().execute(code)

    def test_client_exact_song_gate(self):
        header = self.client.split("function M.new(env)", 1)[0]
        table = re.search(r"local\s+WATHGRITHR_BATTLESONGS\s*=\s*\{([^}]*)\}", header)
        self.assertIsNotNone(table)
        entries = [s.strip() for s in table[1].split(",") if s.strip()]
        self.assertCountEqual([re.sub(r"\s+", "", s) for s in entries],
                              [song + "=true" for song in SONGS])

        public, gate = self.apply_command.split("if not ({", 1)[1].split("})[command.op]", 1)
        ops = set(re.findall(r"(\w+)\s*=\s*true", public))
        self.assertTrue({"move", "craft"} <= ops)
        self.assertNotIn("deploy_structure_item", public)
        self.assertNotIn("use_inventory_item", public)
        # Exact conjunction excludes malformed args, aliases, prefix matches and non-song items.
        self.assertEqual(gate.split(), """
            and not (command.op=="deploy_structure_item" and type(command.args)=="table" and command.args.prefab=="trap")
            and not (command.op=="use_inventory_item" and type(command.args)=="table"
                     and type(command.args.prefab)=="string" and WATHGRITHR_BATTLESONGS[command.args.prefab]) then
                save_result(command.id,"failed","unsupported_action",command.revision);return
            end
            self:send(command.op,command.args,nil,command.id)
        """.split())

    def test_client_replay_and_intent_before_forwarding(self):
        replay, intent = self.apply_command.split("local binding=", 1)
        self.assertIn("if self.seen[command.id] then return end", replay)
        self.assertLess(replay.index("if self.seen[command.id]"), replay.index("self.seen[command.id]=true"))
        self.assertIn("self.seen_order[#self.seen_order+1]=command.id", replay)
        self.assertIn("if #self.seen_order>128 then self.seen[table.remove(self.seen_order,1)]=nil end", replay)
        self.assertIn('if command.revision~=self.control.revision or command.token~=self.token '
                      'or (not binding and not self:ready()) then '
                      'save_result(command.id,"interrupted","client_intent_changed",command.revision);return end '
                      'if not ({', " ".join(intent.split()))
        self.assertEqual(self.apply_command.count("self:send("), 1)

    def test_server_escape_cleared_only_after_acceptance(self):
        request = self.server.split("function self:request(player,q)", 1)[1].split("function self:tick()", 1)[0]
        self.assertIn('and q.op~="use_inventory_item" then send(r,q,"failed","enemy_targeting");return end', request)
        dispatch, immediate = request.split("local ok,reason=dispatch_action(r,q,now)", 1)
        before_begin, accepted = dispatch.split("local accepted,reason=env.begin(rec.buddy,req,rec)", 1)
        self.assertNotRegex(before_begin, r"\b(?:rec|r)\.escape\s*=")
        self.assertTrue(accepted.strip().startswith('if not accepted then return false,reason or "native_action_rejected" end'))
        self.assertRegex(accepted, r'elseif req.op=="kite_to_landmark" or req.op=="use_inventory_item" then\s+rec.escape=nil')
        # Queuing a delayed song must also preserve escape until the callback runs.
        delayed = accepted.split("if delay_ms>0 then", 1)[1]
        self.assertRegex(delayed, r'^\s*if q\.op=="attack" or q\.op=="equip" then\s+r\.escape=nil')
        self.assertEqual(len(re.findall(r"r\.escape\s*=", delayed)), 1)
        self.assertIn("q._dispatch=dispatch_action", delayed)
        self.assertTrue(immediate.strip().startswith('if not ok then send(r,q,"failed",reason or "action_rejected");return end'))
        self.assertIn('or q.op=="use_inventory_item" then r.escape=nil end', immediate)

    def test_client_song_forwarding_and_rejections(self):
        songs = ",".join(f'"{song}"' for song in sorted(SONGS))
        self.run_lua("local songs={" + songs + "}\n" + """
            local sent={}
            local client=dofile(scripts.."jev_companion_client.lua").new({
                nonce="client", now=function() return 10 end,
                send=function(q) sent[#sent+1]=q end,
            })
            client.token="bound"
            client.control.revision=3
            client.snapshot={bound=true, token=client.token, revision=3}
            client.last_snapshot=10
            local seq=0
            local function command(args,op)
                seq=seq+1
                return {id="cmd"..seq, op=op or "use_inventory_item", args=args, token="bound", revision=3}
            end
            local function forward(cmd)
                local n=#sent
                client:apply_command(cmd)
                assert(#sent==n+1,cmd.id)
                local q=sent[n+1]
                assert(q.op==cmd.op and q.args==cmd.args and q.token==cmd.token and q.revision==cmd.revision)
                assert(client.requests[q.id].backend_id==cmd.id and not client.results[cmd.id])
                client:apply_command(cmd)
                assert(#sent==n+1,"duplicate "..cmd.id)
            end
            local function reject(cmd,reason)
                local n=#sent
                client:apply_command(cmd)
                local result=client.results[cmd.id]
                assert(#sent==n and result,cmd.id)
                assert(result.status==(reason and "interrupted" or "failed"))
                assert(result.reason==(reason or "unsupported_action"),result.reason)
            end
            for _,song in ipairs(songs) do forward(command({prefab=song})) end
            forward(command({prefab="trap",x=1,z=2},"deploy_structure_item"))
            forward(command({x=1,z=2},"move"))
            forward(command({recipe="axe"},"craft"))
            reject(command({prefab=songs[1]},"deploy_structure_item"))
            reject(command(nil))
            for _,args in ipairs({"bad",42,{}, {prefab=1}, {prefab=false}, {prefab={}}}) do
                reject(command(args))
            end
            for _,item in ipairs({"battlesong_fake","battlesong_","battlesong_container",songs[1].."_mod",
                                  "book_birds","sewing_kit","torch","meat","trap"}) do
                reject(command({prefab=item}))
            end
            local stale=command({prefab=songs[1]})
            stale.revision=2
            reject(stale,"client_intent_changed")
            local wrong=command({prefab=songs[1]})
            wrong.token="other"
            reject(wrong,"client_intent_changed")
            client.snapshot.bound=false
            reject(command({prefab=songs[1]}),"client_intent_changed")
        """)

    def test_client_to_server_escape_on_song_start(self):
        self.run_lua("""
            package.loaded["jev_continuous"]={}
            package.loaded["jev_camp_memory"]={}
            local P=dofile(scripts.."jev_nextgen_primitives.lua").new({},{},{})
            local Client=dofile(scripts.."jev_companion_client.lua")
            local Server=dofile(scripts.."jev_companion_server.lua")
            local function valid() return true end
            local function check(delay,character,slots,reason)
                local now,client,begun=0,nil,false
                local function clock() return now end
                local player={userid="owner",IsValid=valid}
                local item={prefab="battlesong_durability",IsValid=valid,songdata={},components={singable={}}}
                local buddy={GUID=17,prefab=character,IsValid=valid,components={
                    inventory={maxslots=1,itemslots={item}},
                    singinginspiration={available_slots=slots,CanAddSong=function() return slots>0 end},
                }}
                local escape={}
                local server=Server.new({
                    now=clock,action_delay_ms=delay,find_buddy=function() return buddy end,
                    dead=function() return false end,stop=function() end,
                    snapshot=function(_,_,r) return {bound=true,token=r.token,revision=r.revision} end,
                    reply=function(_,packet) client:receive(packet) end,
                    begin=function(a,q,r)
                        assert(r.escape==escape,"escape cleared before begin")
                        begun=true
                        return P.start(a,q,r)
                    end,
                })
                client=Client.new({now=clock,nonce="test",send=function(q) server:request(player,q) end})
                client:send("bind")
                local r=server.owners[player.userid]
                r.escape=escape
                client:apply_command({id="song",op="use_inventory_item",args={prefab=item.prefab},
                                      token=client.token,revision=client.control.revision})
                if delay>0 then
                    assert(not begun and r.escape==escape and client.results.song.reason=="delayed")
                    now=delay/1000
                    server:tick()
                end
                assert(begun,"song never reached begin")
                local result=client.results.song
                if reason then
                    assert(result.status=="failed" and result.reason==reason,result.reason)
                    assert(r.escape==escape and not r.active,reason)
                else
                    assert(result.status=="running" and r.active and r.escape==nil)
                end
            end
            for _,delay in ipairs({0,100}) do
                check(delay,"wickerbottom",1,"wathgrithr_only")
                check(delay,"wendy",1,"wathgrithr_only")
                check(delay,"wathgrithr",0,"inspiration_too_low")
                check(delay,"wathgrithr",1)
            end
        """)

    def test_exports_whitelist_and_watch_list(self):
        self.assertIn("function M.wathgrithr_stage(a)", self.primitives)
        self.assertIn("P.wathgrithr_stage = M.wathgrithr_stage", self.primitives)
        self.assertIn("state.wathgrithr_stage=nextgen.wathgrithr_stage(a)", self.world)
        block = self.primitives.split("local WATHGRITHR_BATTLESONGS = {")[1].split("\n}")[0]
        rows = re.findall(r'(\w+) = \{ instant = (true|false), skill = (nil|"\w+") \}', block)
        self.assertEqual({name for name, _, _ in rows}, SONGS)
        for name, instant, skill in rows:
            self.assertEqual(instant == "true", name in INSTANT)
            self.assertEqual(skill.strip('"'), SKILLS.get(name, "nil"))
        defaults = self.actions.split("local DEFAULT_RECIPES={")[1].split("}")[0]
        base = set(re.findall(r'"(\w+)"', defaults))
        self.assertTrue({"axe", "torch", "campfire", "cookpot", "icebox", "heatrock", "beefalohat"} <= base)
        extra = self.actions.split("local WATHGRITHR_RECIPES={")[1].split("}")[0]
        watched = set(re.findall(r'"(\w+)"', extra))
        self.assertTrue({"birdcage", "wathgrithr_improvedhat", "wathgrithr_shield", "spear_wathgrithr_lightning",
                         "saddle_wathgrithr", "battlesong_container", AURA, "battlesong_healthgain",
                         "battlesong_sanitygain", "battlesong_sanityaura", TAUNT, "battlesong_instant_panic"} <= watched)
        self.assertLessEqual(len(base | watched | {"trap"}), 64)

    def test_compile_and_watch_under_pressure(self):
        # Run the production closure without booting unrelated game modules.
        defaults = next(line for line in self.actions.splitlines() if line.startswith("local DEFAULT_RECIPES="))
        watch = self.actions[self.actions.index("local WATHGRITHR_RECIPES="):self.actions.index("local function prototype(")]
        self.run_lua(defaults + "\n" + watch + """
            for _,name in ipairs({"jev_nextgen_primitives", "jev_companion_world", "jev_companion_actions"}) do
                assert(loadfile(scripts..name..".lua"))
            end
            local wig, other = {prefab="wathgrithr"}, {prefab="wendy"}
            for i=1,100 do
                watch(wig,"temp_"..i)
                watch(other,"temp_"..i)
            end
            assert(#wig._jev_companion_recipes==64 and #other._jev_companion_recipes==48)
            local seen={}
            for _,id in ipairs(wig._jev_companion_recipes) do assert(not seen[id]);seen[id]=true end
            for _,id in ipairs(DEFAULT_RECIPES) do assert(seen[id],id) end
            for _,id in ipairs(WATHGRITHR_RECIPES) do assert(seen[id],id) end
            assert(seen.temp_100 and not seen.temp_1)
            assert(other._jev_companion_recipes[1]=="temp_53")
        """)

    def test_headless_skills_are_read_only(self):
        code = self.world[self.world.index("local tree=a.components.skilltreeupdater"):
                          self.world.index("if native.can_roast_acorn then")]
        self.run_lua("""
            local tree={GetActivatedSkills=function() return {z=true,a=true,b=false} end}
            local a={prefab="wathgrithr",components={skilltreeupdater=tree}}
            local function read()
                local state={}
        """ + code + """
                return state.character_skills
            end
            assert(table.concat(read().active,",")=="a,z" and read().available==nil)
            tree.GetAvailableSkillPoints=function() error("no profile") end
            assert(read().active[1]=="a" and read().available==nil)
            tree.GetAvailableSkillPoints=function() return 0 end
            assert(read().available==0 and read().prefab==a.prefab)
        """)

    def test_stage_revalidation_and_actual_song_effects(self):
        self.run_lua("""
            package.loaded["jev_camp_memory"]={}
            local P=dofile(scripts.."jev_nextgen_primitives.lua").new({},{},{})
            local valid=function() return true end
            local si={current=25,max=100,available_slots=1,active_songs={}}
            function si:IsSongActive(song) return self.active_songs[1]==song end
            function si:CanAddSong(song,item)
                assert(item.songdata==song)
                return self.current>=16.66 and (song.INSTANT or #self.active_songs<self.available_slots)
            end
            local a={prefab="wathgrithr",IsValid=valid,components={singinginspiration=si}}
            local item={prefab="battlesong_durability",IsValid=valid,songdata={NAME="DURABILITY"},
                        components={singable={}}}
            local q={op="use_inventory_item",args={prefab=item.prefab}}
            local inv={maxslots=2,itemslots={item,{prefab="battlesong_fake",IsValid=valid}}}
            a.components.inventory=inv
            local function blocked(why)
                local ok,reason=P.start(a,q)
                assert(ok==false and reason==why,reason)
            end
            local function step(status,why)
                local result,reason,data=P.step(a,q)
                assert(result==status and reason==why,reason)
                return data
            end
            local stage=P.wathgrithr_stage(a)
            assert(#stage.carried_songs==1 and stage.carried_songs[1].can_sing)
            assert(stage.singable_now[1]==item.prefab and stage.inspiration==25 and stage.inspiration_max==100)
            assert(P.start(a,q))
            a.prefab="wendy"
            assert(P.wathgrithr_stage(a)==nil)
            step("failed","wathgrithr_only")
            a.prefab="wathgrithr"
            a.components.singinginspiration=nil
            blocked("singing_unavailable")
            a.components.singinginspiration=si
            inv.itemslots[1]=nil
            blocked("item_not_carried")
            inv.itemslots[1]=item
            item.components.singable=nil
            blocked("song_component_missing")
            item.components.singable={Sing=function() error("failed") end}
            assert(P.start(a,q))
            step("failed","sing_error")
            item.components.singable.Sing=function() end
            step("failed","song_did_not_activate")
            si.available_slots=0
            blocked("inspiration_too_low")
            si.available_slots=1
            si.active_songs={{ITEM_NAME="battlesong_healthgain"}}
            assert(P.wathgrithr_stage(a).active_songs[1]=="battlesong_healthgain")
            blocked("song_slots_full")
            si.active_songs={}
            item.components.singable.Sing=function(_,actor) assert(actor==a);si.active_songs={item.songdata} end
            assert(P.start(a,q))
            local data=step("completed","song_sung")
            assert(data.active_songs[1]==item.prefab and not data.instant and data.available_slots==1)
            blocked("song_already_active")
            stage=P.wathgrithr_stage(a)
            assert(stage.carried_songs[1].active and #stage.singable_now==0)

            item.prefab="battlesong_instant_revive"
            q.args.prefab=item.prefab
            item.songdata={INSTANT=true,ITEM_NAME=item.prefab}
            blocked("skill_required")
            a.components.skilltreeupdater={IsActivated=function(_,id) return id=="wathgrithr_songs_revivewarrior" end}
            local charged=true
            item.components.rechargeable={IsCharged=function() return charged end}
            assert(P.start(a,q))
            charged=false
            step("failed","song_on_cooldown")
            assert(P.wathgrithr_stage(a).carried_songs[1].cooldown_ready==false)
            charged=true
            si.current=30.009
            item.components.singable.Sing=function() end
            step("failed","song_did_not_activate")
            item.components.singable.Sing=function() charged=false end
            assert(step("completed","song_sung").instant)
            charged=true
            item.components.singable.Sing=function() si.current=12 end
            data=step("completed","song_sung")
            assert(data.inspiration_before==30.01 and data.inspiration_after==12)
            blocked("inspiration_too_low")
            q.args.prefab="battlesong_fake"
            blocked("not_in_use_whitelist")
        """)

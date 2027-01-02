-- Server components only. No owner inventory, free materials or console execution.
local CampMemory=require("jev_camp_memory")
local M={}
local Storage=require("jev_companion_storage")
local Continuous=require("jev_continuous")
local Nursery=require("jev_nursery")
local Buildings=require("jev_layout/buildings")
local TREES={evergreen={"log","pinecone"},evergreen_sparse={"log","pinecone"},deciduoustree={"log","acorn"},twiggytree={"log","twigs","twiggy_nut"}}
local ROCKS={rock1={"rocks","flint","nitre"},rock2={"rocks","flint","goldnugget"},rock_flintless={"rocks"},rock_flintless_med={"rocks"},rock_flintless_low={"rocks"},rock_ice={"ice"}}
local DIGGABLES={grass={"dug_grass"},sapling={"dug_sapling"},berrybush={"dug_berrybush"},berrybush2={"dug_berrybush2"},berrybush_juicy={"dug_berrybush_juicy"}}
local WORK_ACTIONS={"CHOP","MINE","DIG","HAMMER"}
local FIRE_PREFABS={campfire=true,firepit=true,coldfire=true,coldfirepit=true,firesuppressor=true}
-- Ice Flingomatic whitelist mods (e.g. workshop-1845106626) add the "burnt" tag
-- to hearths so flingomatics ignore them; hearths cannot burn into burnt structures.
local HEARTH_PREFABS={campfire=true,firepit=true,coldfire=true,coldfirepit=true}
local function is_burnt(e) return e:HasTag("burnt") and not HEARTH_PREFABS[e.prefab] end
local DEPLOYABLES={dug_grass=true,dug_sapling=true,dug_berrybush=true,dug_berrybush2=true,dug_berrybush_juicy=true,pinecone=true,acorn=true,twiggy_nut=true}
local FERTILIZERS={spoiled_food=true,poop=true,guano=true,compost=true,glommerfuel=true}
local DRYABLE_MEATS={meat=true,smallmeat=true,monstermeat=true,drumstick=true,froglegs=true,fishmeat=true,fishmeat_small=true}
local FUEL_PREFABS={log=true,charcoal=true,pinecone=true,twiggy_nut=true,twigs=true,cutgrass=true,nitre=true,poop=true,guano=true}
local SAFE_MEALS={
    meatballs=true,ratatouille=true,perogies=true,baconeggs=true,bonestew=true,bunnystew=true,
    honeyham=true,honeynuggets=true,taffy=true,trailmix=true,dragonpie=true,
    frogglebunwich=true,talleggs=true,vegstinger=true,salsa=true,mashedpotatoes=true,potatotornado=true,
}
local IGNITE_TREES={evergreen=true,evergreen_sparse=true,deciduoustree=true,twiggytree=true}
local RAW_CAPS={red_cap=true,green_cap=true,blue_cap=true}
local MEAL_CATALOG={
    {product="ratatouille",ingredients={"carrot","carrot","carrot","carrot"},cook_seconds=20},
    {product="ratatouille",ingredients={"berries","berries","carrot","carrot"},cook_seconds=20},
    {product="meatballs",ingredients={"berries","berries","berries","meat"},cook_seconds=15},
    {product="meatballs",ingredients={"berries","berries","berries","smallmeat"},cook_seconds=15},
    {product="meatballs",ingredients={"berries","berries","berries","monstermeat"},cook_seconds=15},
    {product="meatballs",ingredients={"ice","ice","ice","monstermeat"},cook_seconds=15},
    {product="meatballs",ingredients={"froglegs","ice","ice","monstermeat"},cook_seconds=15},
    {product="bunnystew",ingredients={"froglegs","ice","ice","ice"},cook_seconds=10},
    {product="meatballs",ingredients={"froglegs","froglegs","froglegs","monstermeat"},cook_seconds=15},
    {product="meatballs",ingredients={"froglegs","froglegs","froglegs","froglegs"},cook_seconds=15},
    {product="meatballs",ingredients={"acorn","acorn","acorn","monstermeat"},cook_seconds=15},
    {product="meatballs",ingredients={"acorn","acorn","berries","monstermeat"},cook_seconds=15},
    {product="meatballs",ingredients={"acorn","berries","berries","monstermeat"},cook_seconds=15},
    {product="meatballs",ingredients={"ice","ice","berries","monstermeat"},cook_seconds=15},
    {product="meatballs",ingredients={"ice","berries","berries","monstermeat"},cook_seconds=15},
    {product="meatballs",ingredients={"ice","ice","acorn","monstermeat"},cook_seconds=15},
    {product="meatballs",ingredients={"ice","acorn","acorn","monstermeat"},cook_seconds=15},
    {product="meatballs",ingredients={"ice","acorn","berries","monstermeat"},cook_seconds=15},
    {product="meatballs",ingredients={"berries","berries","berries","froglegs"},cook_seconds=15},
    {product="frogglebunwich",ingredients={"carrot","carrot","carrot","froglegs"},cook_seconds=40},
    {product="frogglebunwich",ingredients={"carrot","froglegs","twigs","twigs"},cook_seconds=40},
    {product="talleggs",ingredients={"carrot","tallbirdegg","twigs","twigs"},cook_seconds=40},
    {product="talleggs",ingredients={"berries","berries","carrot","tallbirdegg"},cook_seconds=40},
    {product="potatotornado",ingredients={"berries","potato","twigs","twigs"},cook_seconds=15},
    {product="potatotornado",ingredients={"ice","potato","twigs","twigs"},cook_seconds=15},
    {product="potatotornado",ingredients={"carrot","potato","twigs","twigs"},cook_seconds=15},
    {product="mashedpotatoes",ingredients={"berries","garlic","potato","potato"},cook_seconds=20},
    {product="mashedpotatoes",ingredients={"carrot","garlic","potato","potato"},cook_seconds=20},
    {product="mashedpotatoes",ingredients={"garlic","potato","potato","potato"},cook_seconds=20},
    {product="mashedpotatoes",ingredients={"garlic","potato","potato","pumpkin"},cook_seconds=20},
    {product="mashedpotatoes",ingredients={"garlic","ice","potato","potato"},cook_seconds=20},
    {product="salsa",ingredients={"berries","berries","onion","tomato"},cook_seconds=10},
    {product="salsa",ingredients={"carrot","carrot","onion","tomato"},cook_seconds=10},
    {product="salsa",ingredients={"berries","carrot","onion","tomato"},cook_seconds=10},
    {product="salsa",ingredients={"onion","tomato","tomato","tomato"},cook_seconds=10},
    {product="salsa",ingredients={"onion","potato","potato","tomato"},cook_seconds=10},
    {product="salsa",ingredients={"ice","ice","onion","tomato"},cook_seconds=10},
    {product="vegstinger",ingredients={"carrot","carrot","ice","tomato"},cook_seconds=10},
    {product="vegstinger",ingredients={"asparagus","carrot","carrot","ice"},cook_seconds=10},
    {product="vegstinger",ingredients={"asparagus","asparagus","asparagus","ice"},cook_seconds=10},
    {product="vegstinger",ingredients={"ice","tomato","tomato","tomato"},cook_seconds=10},
    {product="vegstinger",ingredients={"carrot","ice","tomato","tomato"},cook_seconds=10},
    {product="vegstinger",ingredients={"asparagus","carrot","ice","tomato"},cook_seconds=10},
    {product="vegstinger",ingredients={"blue_cap","carrot","ice","tomato"},cook_seconds=10},
    {product="vegstinger",ingredients={"carrot","green_cap","ice","tomato"},cook_seconds=10},
    {product="vegstinger",ingredients={"asparagus","blue_cap","carrot","ice"},cook_seconds=10},
    {product="vegstinger",ingredients={"asparagus","carrot","green_cap","ice"},cook_seconds=10},
    {product="talleggs",ingredients={"blue_cap","blue_cap","tallbirdegg","twigs"},cook_seconds=40},
    {product="talleggs",ingredients={"green_cap","green_cap","tallbirdegg","twigs"},cook_seconds=40},
    {product="meatballs",ingredients={"berries","berries","berries","fishmeat_small"},cook_seconds=15},
    {product="meatballs",ingredients={"carrot","carrot","carrot","meat"},cook_seconds=15},
    {product="meatballs",ingredients={"carrot","carrot","carrot","smallmeat"},cook_seconds=15},
    {product="meatballs",ingredients={"carrot","carrot","carrot","monstermeat"},cook_seconds=15},
    {product="meatballs",ingredients={"berries_juicy","berries_juicy","berries_juicy","meat"},cook_seconds=15},
    {product="meatballs",ingredients={"berries_juicy","berries_juicy","berries_juicy","smallmeat"},cook_seconds=15},
    {product="meatballs",ingredients={"berries_juicy","berries_juicy","berries_juicy","monstermeat"},cook_seconds=15},
    {product="meatballs",ingredients={"berries","carrot","berries","smallmeat"},cook_seconds=15},
    {product="meatballs",ingredients={"berries","carrot","berries","monstermeat"},cook_seconds=15},
    {product="meatballs",ingredients={"berries","carrot","berries","meat"},cook_seconds=15},
    {product="meatballs",ingredients={"berries","carrot","carrot","smallmeat"},cook_seconds=15},
    {product="meatballs",ingredients={"berries","carrot","carrot","monstermeat"},cook_seconds=15},
    {product="meatballs",ingredients={"berries","carrot","carrot","meat"},cook_seconds=15},
    {product="meatballs",ingredients={"berries","berries","berries","drumstick"},cook_seconds=15},
    {product="meatballs",ingredients={"berries_juicy","berries_juicy","berries_juicy","drumstick"},cook_seconds=15},
    {product="meatballs",ingredients={"carrot","carrot","carrot","drumstick"},cook_seconds=15},
    {product="meatballs",ingredients={"berries","carrot","berries","drumstick"},cook_seconds=15},
    {product="meatballs",ingredients={"berries","carrot","carrot","drumstick"},cook_seconds=15},
    {product="meatballs",ingredients={"berries","berries","red_cap","meat"},cook_seconds=15},
    {product="meatballs",ingredients={"berries","carrot","red_cap","meat"},cook_seconds=15},
    {product="meatballs",ingredients={"red_cap","red_cap","red_cap","meat"},cook_seconds=15},
    {product="meatballs",ingredients={"berries","berries","red_cap","smallmeat"},cook_seconds=15},
    {product="meatballs",ingredients={"berries","carrot","red_cap","smallmeat"},cook_seconds=15},
    {product="meatballs",ingredients={"red_cap","red_cap","red_cap","smallmeat"},cook_seconds=15},
    {product="meatballs",ingredients={"berries","berries","red_cap","monstermeat"},cook_seconds=15},
    {product="meatballs",ingredients={"berries","carrot","red_cap","monstermeat"},cook_seconds=15},
    {product="meatballs",ingredients={"berries","red_cap","red_cap","monstermeat"},cook_seconds=15},
    {product="meatballs",ingredients={"carrot","red_cap","red_cap","monstermeat"},cook_seconds=15},
    {product="meatballs",ingredients={"carrot","carrot","red_cap","monstermeat"},cook_seconds=15},
    {product="meatballs",ingredients={"red_cap","red_cap","red_cap","monstermeat"},cook_seconds=15},
    {product="meatballs",ingredients={"berries","berries","red_cap","drumstick"},cook_seconds=15},
    {product="meatballs",ingredients={"berries","carrot","red_cap","drumstick"},cook_seconds=15},
    {product="meatballs",ingredients={"red_cap","red_cap","red_cap","drumstick"},cook_seconds=15},
    {product="meatballs",ingredients={"berries","berries","green_cap","meat"},cook_seconds=15},
    {product="meatballs",ingredients={"berries","carrot","green_cap","meat"},cook_seconds=15},
    {product="meatballs",ingredients={"green_cap","green_cap","green_cap","meat"},cook_seconds=15},
    {product="meatballs",ingredients={"berries","berries","green_cap","smallmeat"},cook_seconds=15},
    {product="meatballs",ingredients={"berries","carrot","green_cap","smallmeat"},cook_seconds=15},
    {product="meatballs",ingredients={"green_cap","green_cap","green_cap","smallmeat"},cook_seconds=15},
    {product="meatballs",ingredients={"berries","berries","green_cap","monstermeat"},cook_seconds=15},
    {product="meatballs",ingredients={"berries","carrot","green_cap","monstermeat"},cook_seconds=15},
    {product="meatballs",ingredients={"berries","green_cap","green_cap","monstermeat"},cook_seconds=15},
    {product="meatballs",ingredients={"carrot","green_cap","green_cap","monstermeat"},cook_seconds=15},
    {product="meatballs",ingredients={"carrot","carrot","green_cap","monstermeat"},cook_seconds=15},
    {product="meatballs",ingredients={"green_cap","green_cap","green_cap","monstermeat"},cook_seconds=15},
    {product="meatballs",ingredients={"garlic","garlic","green_cap","monstermeat"},cook_seconds=15},
    {product="meatballs",ingredients={"garlic","green_cap","green_cap","monstermeat"},cook_seconds=15},
    {product="meatballs",ingredients={"berries","garlic","green_cap","monstermeat"},cook_seconds=15},
    {product="meatballs",ingredients={"carrot","garlic","green_cap","monstermeat"},cook_seconds=15},
    {product="meatballs",ingredients={"berries","garlic","garlic","monstermeat"},cook_seconds=15},
    {product="meatballs",ingredients={"carrot","garlic","garlic","monstermeat"},cook_seconds=15},
    {product="meatballs",ingredients={"berries","berries","green_cap","drumstick"},cook_seconds=15},
    {product="meatballs",ingredients={"berries","carrot","green_cap","drumstick"},cook_seconds=15},
    {product="meatballs",ingredients={"green_cap","green_cap","green_cap","drumstick"},cook_seconds=15},
    {product="meatballs",ingredients={"berries","berries","blue_cap","meat"},cook_seconds=15},
    {product="meatballs",ingredients={"berries","carrot","blue_cap","meat"},cook_seconds=15},
    {product="meatballs",ingredients={"blue_cap","blue_cap","blue_cap","meat"},cook_seconds=15},
    {product="meatballs",ingredients={"berries","berries","blue_cap","smallmeat"},cook_seconds=15},
    {product="meatballs",ingredients={"berries","carrot","blue_cap","smallmeat"},cook_seconds=15},
    {product="meatballs",ingredients={"blue_cap","blue_cap","blue_cap","smallmeat"},cook_seconds=15},
    {product="meatballs",ingredients={"berries","berries","blue_cap","monstermeat"},cook_seconds=15},
    {product="meatballs",ingredients={"berries","carrot","blue_cap","monstermeat"},cook_seconds=15},
    {product="meatballs",ingredients={"berries","blue_cap","blue_cap","monstermeat"},cook_seconds=15},
    {product="meatballs",ingredients={"carrot","blue_cap","blue_cap","monstermeat"},cook_seconds=15},
    {product="meatballs",ingredients={"carrot","carrot","blue_cap","monstermeat"},cook_seconds=15},
    {product="meatballs",ingredients={"blue_cap","blue_cap","blue_cap","monstermeat"},cook_seconds=15},
    {product="meatballs",ingredients={"berries","berries","blue_cap","drumstick"},cook_seconds=15},
    {product="meatballs",ingredients={"berries","carrot","blue_cap","drumstick"},cook_seconds=15},
    {product="meatballs",ingredients={"blue_cap","blue_cap","blue_cap","drumstick"},cook_seconds=15},
    {product="meatballs",ingredients={"berries","berries","potato","meat"},cook_seconds=15},
    {product="meatballs",ingredients={"potato","potato","potato","meat"},cook_seconds=15},
    {product="meatballs",ingredients={"berries","berries","potato","smallmeat"},cook_seconds=15},
    {product="meatballs",ingredients={"potato","potato","potato","smallmeat"},cook_seconds=15},
    {product="meatballs",ingredients={"berries","berries","potato","monstermeat"},cook_seconds=15},
    {product="meatballs",ingredients={"potato","potato","potato","monstermeat"},cook_seconds=15},
    {product="meatballs",ingredients={"berries","berries","potato","drumstick"},cook_seconds=15},
    {product="meatballs",ingredients={"potato","potato","potato","drumstick"},cook_seconds=15},
    {product="meatballs",ingredients={"berries","berries","tomato","meat"},cook_seconds=15},
    {product="meatballs",ingredients={"tomato","tomato","tomato","meat"},cook_seconds=15},
    {product="meatballs",ingredients={"berries","berries","tomato","smallmeat"},cook_seconds=15},
    {product="meatballs",ingredients={"tomato","tomato","tomato","smallmeat"},cook_seconds=15},
    {product="meatballs",ingredients={"berries","berries","tomato","monstermeat"},cook_seconds=15},
    {product="meatballs",ingredients={"tomato","tomato","tomato","monstermeat"},cook_seconds=15},
    {product="meatballs",ingredients={"berries","berries","tomato","drumstick"},cook_seconds=15},
    {product="meatballs",ingredients={"tomato","tomato","tomato","drumstick"},cook_seconds=15},
    {product="frogglebunwich",ingredients={"berries","berries","carrot","froglegs"},cook_seconds=40},
    {product="frogglebunwich",ingredients={"red_cap","froglegs","twigs","twigs"},cook_seconds=40},
    {product="frogglebunwich",ingredients={"berries","berries","red_cap","froglegs"},cook_seconds=40},
    {product="frogglebunwich",ingredients={"green_cap","froglegs","twigs","twigs"},cook_seconds=40},
    {product="frogglebunwich",ingredients={"berries","berries","green_cap","froglegs"},cook_seconds=40},
    {product="frogglebunwich",ingredients={"blue_cap","froglegs","twigs","twigs"},cook_seconds=40},
    {product="frogglebunwich",ingredients={"berries","berries","blue_cap","froglegs"},cook_seconds=40},
    {product="frogglebunwich",ingredients={"potato","froglegs","twigs","twigs"},cook_seconds=40},
    {product="frogglebunwich",ingredients={"berries","berries","potato","froglegs"},cook_seconds=40},
    {product="frogglebunwich",ingredients={"tomato","froglegs","twigs","twigs"},cook_seconds=40},
    {product="frogglebunwich",ingredients={"berries","berries","tomato","froglegs"},cook_seconds=40},
    {product="perogies",ingredients={"bird_egg","carrot","berries","drumstick"},cook_seconds=20},
    {product="perogies",ingredients={"bird_egg","carrot","berries","froglegs"},cook_seconds=20},
    {product="perogies",ingredients={"bird_egg","red_cap","berries","drumstick"},cook_seconds=20},
    {product="perogies",ingredients={"bird_egg","red_cap","berries","froglegs"},cook_seconds=20},
    {product="perogies",ingredients={"bird_egg","red_cap","berries","smallmeat"},cook_seconds=20},
    {product="perogies",ingredients={"bird_egg","red_cap","berries","monstermeat"},cook_seconds=20},
    {product="perogies",ingredients={"bird_egg","green_cap","berries","drumstick"},cook_seconds=20},
    {product="perogies",ingredients={"bird_egg","green_cap","berries","froglegs"},cook_seconds=20},
    {product="perogies",ingredients={"bird_egg","green_cap","berries","smallmeat"},cook_seconds=20},
    {product="perogies",ingredients={"bird_egg","green_cap","berries","monstermeat"},cook_seconds=20},
    {product="perogies",ingredients={"bird_egg","blue_cap","berries","drumstick"},cook_seconds=20},
    {product="perogies",ingredients={"bird_egg","blue_cap","berries","froglegs"},cook_seconds=20},
    {product="perogies",ingredients={"bird_egg","blue_cap","berries","smallmeat"},cook_seconds=20},
    {product="perogies",ingredients={"bird_egg","blue_cap","berries","monstermeat"},cook_seconds=20},
    {product="perogies",ingredients={"bird_egg","potato","berries","drumstick"},cook_seconds=20},
    {product="perogies",ingredients={"bird_egg","potato","berries","froglegs"},cook_seconds=20},
    {product="perogies",ingredients={"bird_egg","potato","berries","smallmeat"},cook_seconds=20},
    {product="perogies",ingredients={"bird_egg","potato","berries","monstermeat"},cook_seconds=20},
    {product="perogies",ingredients={"bird_egg","potato","berries","meat"},cook_seconds=20},
    {product="perogies",ingredients={"bird_egg","tomato","berries","drumstick"},cook_seconds=20},
    {product="perogies",ingredients={"bird_egg","tomato","berries","froglegs"},cook_seconds=20},
    {product="perogies",ingredients={"bird_egg","tomato","berries","smallmeat"},cook_seconds=20},
    {product="perogies",ingredients={"bird_egg","tomato","berries","monstermeat"},cook_seconds=20},
    {product="perogies",ingredients={"bird_egg","tomato","berries","meat"},cook_seconds=20},
    {product="perogies",ingredients={"bird_egg","carrot","berries","meat"},cook_seconds=20},
    {product="perogies",ingredients={"bird_egg","carrot","berries","smallmeat"},cook_seconds=20},
    {product="perogies",ingredients={"bird_egg","carrot","berries","monstermeat"},cook_seconds=20},
    {product="perogies",ingredients={"bird_egg","carrot","carrot","meat"},cook_seconds=20},
    {product="perogies",ingredients={"bird_egg","carrot","carrot","smallmeat"},cook_seconds=20},
    {product="perogies",ingredients={"bird_egg","carrot","carrot","monstermeat"},cook_seconds=20},
    {product="perogies",ingredients={"bird_egg","carrot","ice","meat"},cook_seconds=20},
    {product="perogies",ingredients={"bird_egg","carrot","ice","monstermeat"},cook_seconds=20},
    {product="perogies",ingredients={"bird_egg","red_cap","berries","meat"},cook_seconds=20},
    {product="perogies",ingredients={"bird_egg","green_cap","berries","meat"},cook_seconds=20},
    {product="perogies",ingredients={"bird_egg","blue_cap","berries","meat"},cook_seconds=20},
    {product="baconeggs",ingredients={"bird_egg","bird_egg","meat","smallmeat"},cook_seconds=40},
    {product="baconeggs",ingredients={"bird_egg","bird_egg","meat","monstermeat"},cook_seconds=40},
    {product="baconeggs",ingredients={"bird_egg","bird_egg","meat","meat"},cook_seconds=40},
    {product="baconeggs",ingredients={"bird_egg","bird_egg","smallmeat","monstermeat"},cook_seconds=40},
    {product="bonestew",ingredients={"meat","meat","meat","berries"},cook_seconds=15},
    {product="bonestew",ingredients={"meat","meat","meat","carrot"},cook_seconds=15},
    {product="bonestew",ingredients={"meat","meat","smallmeat","smallmeat"},cook_seconds=15},
    {product="bonestew",ingredients={"meat","meat","monstermeat","smallmeat"},cook_seconds=15},
    {product="honeyham",ingredients={"meat","meat","honey","honey"},cook_seconds=40},
    {product="honeyham",ingredients={"meat","meat","honey","berries"},cook_seconds=40},
    {product="honeyham",ingredients={"meat","monstermeat","honey","honey"},cook_seconds=40},
    {product="honeyham",ingredients={"meat","monstermeat","honey","berries"},cook_seconds=40},
    {product="honeynuggets",ingredients={"meat","honey","berries","berries"},cook_seconds=40},
    {product="honeynuggets",ingredients={"smallmeat","honey","berries","berries"},cook_seconds=40},
    {product="honeynuggets",ingredients={"monstermeat","honey","berries","berries"},cook_seconds=40},
    {product="honeynuggets",ingredients={"smallmeat","smallmeat","honey","honey"},cook_seconds=40},
    {product="taffy",ingredients={"honey","honey","honey","twigs"},cook_seconds=40},
    {product="taffy",ingredients={"honey","honey","honey","berries"},cook_seconds=40},
    {product="taffy",ingredients={"honey","honey","honey","honey"},cook_seconds=40},
    {product="trailmix",ingredients={"acorn_cooked","berries","berries","twigs"},cook_seconds=10},
    {product="trailmix",ingredients={"acorn_cooked","berries","berries","berries"},cook_seconds=10},
    {product="trailmix",ingredients={"acorn_cooked","berries_juicy","berries_juicy","twigs"},cook_seconds=10},
    {product="dragonpie",ingredients={"dragonfruit","twigs","twigs","twigs"},cook_seconds=40},
    {product="dragonpie",ingredients={"dragonfruit","berries","berries","berries"},cook_seconds=40},
    {product="meatballs",ingredients={"berries","berries","berries","plantmeat"},cook_seconds=15},
    {product="meatballs",ingredients={"berries_juicy","berries_juicy","berries_juicy","plantmeat"},cook_seconds=15},
    {product="meatballs",ingredients={"ice","ice","ice","plantmeat"},cook_seconds=15},
    {product="meatballs",ingredients={"berries","berries","carrot","plantmeat"},cook_seconds=15},
    {product="meatballs",ingredients={"berries","carrot","carrot","plantmeat"},cook_seconds=15},
    {product="meatballs",ingredients={"ice","ice","ice","meat"},cook_seconds=15},
    {product="bunnystew",ingredients={"ice","ice","ice","smallmeat"},cook_seconds=10},
    {product="bunnystew",ingredients={"drumstick","ice","ice","ice"},cook_seconds=10},
    {product="meatballs",ingredients={"berries","ice","ice","meat"},cook_seconds=15},
    {product="bunnystew",ingredients={"berries","ice","ice","smallmeat"},cook_seconds=10},
    {product="bunnystew",ingredients={"berries","drumstick","ice","ice"},cook_seconds=10},
    {product="meatballs",ingredients={"berries","berries","ice","meat"},cook_seconds=15},
    {product="meatballs",ingredients={"berries","berries","ice","smallmeat"},cook_seconds=15},
    {product="meatballs",ingredients={"berries","berries","drumstick","ice"},cook_seconds=15},
    {product="meatballs",ingredients={"carrot","ice","ice","meat"},cook_seconds=15},
    {product="bunnystew",ingredients={"carrot","ice","ice","smallmeat"},cook_seconds=10},
    {product="bunnystew",ingredients={"carrot","drumstick","ice","ice"},cook_seconds=10},
    {product="meatballs",ingredients={"carrot","ice","ice","monstermeat"},cook_seconds=15},
    {product="meatballs",ingredients={"carrot","carrot","green_cap","meat"},cook_seconds=15},
    {product="meatballs",ingredients={"carrot","carrot","green_cap","smallmeat"},cook_seconds=15},
    {product="meatballs",ingredients={"carrot","carrot","green_cap","drumstick"},cook_seconds=15},
    {product="meatballs",ingredients={"green_cap","green_cap","red_cap","smallmeat"},cook_seconds=15},
    {product="meatballs",ingredients={"berries","green_cap","green_cap","smallmeat"},cook_seconds=15},
}
local DEFAULT_RECIPES={"researchlab3","researchlab4","dragonflychest","siestahut","tent","firesuppressor","icebox","lightning_rod","meatrack","coldfire","coldfirepit","umbrella","rainhat","grass_umbrella","strawhat","beefalohat","hambat","transistor","bandage","healingsalve","hammer","farm_plow_item","farm_hoe","wateringcan","earmuffshat","winterhat","heatrock","treasurechest","cookpot","shovel","rope","boards","cutstone","researchlab2","researchlab","firepit","campfire","footballhat","backpack","armorwood","spear","fishingrod","torch","pickaxe","axe"}
local NON_COMBAT_ALLY={chester=true,hutch=true,glommer=true,abigail=true,bernie_active=true,bernie_big=true}
local KITE_HITS={
    hound=2,firehound=2,icehound=2,spider_warrior=2,merm=2,pigman=2,pigguard=2,
    tallbird=1,tentacle=1,knight=2,bishop=2,rook=2,leif=3,leif_sparse=3,
    deerclops=2,bearger=2,moose=2,dragonfly=2,koalefant_summer=4,koalefant_winter=4,
}
local NO_KITE={spider=true,frog=true,butterfly=true,bee=true,killerbee=true,mosquito=true,rabbit=true,mole=true}
local function finite(v) return type(v)=="number" and v==v and math.abs(v)<100000 end
-- Entity IDs are not coordinates; real DST worlds routinely use IDs >100000.
local function valid_guid(v) return type(v)=="number" and v==v and v>=1 and v<=9007199254740991 and v%1==0 end
local function identifier(v) return type(v)=="string" and #v<=100 and v:match("^[a-z0-9_]+$") end
function M.new(G,E)
    local A={}
    local function position(e) return E.position(e) end
    local function nearby(a,radius)
        local x,z=position(a);return G.TheSim:FindEntities(x,0,z,radius,nil,{"INLIMBO","FX","DECOR"})
    end
    local function usable(a,e,radius)
        return e and e:IsValid() and e~=a and not e:HasTag("INLIMBO") and not e:HasTag("fire")
            and not e:HasTag("player") and E.distance(a,e)<=(radius or 15)
            and not ((e.components or {}).burnable and e.components.burnable:IsBurning())
    end
    local function carried(a,guid)
        return a.components.inventory:FindItems(function(item) return item.GUID==guid and item:IsValid() end)[1]
    end
    -- Inventory:IsFull checks pockets only. Harvest hands the dish directly
    -- to GiveItem, which can also use a worn backpack or a compatible stack.
    local function has_space(inv)
        if not inv then return false end
        if not inv.IsFull or not inv:IsFull() then return true end
        local pack=inv.GetOverflowContainer and inv:GetOverflowContainer()
        return pack and pack.IsFull and not pack:IsFull()
    end
    -- Raw blue caps can rescue a starving companion. Recheck on the bite,
    -- never substitute a raw bite for a requested sanity roast.
    local function emergency_blue(a,item)
        local c=a.components
        local food=item.components.edible
        local age=item.components.perishable
        return item.prefab=="blue_cap" and c.hunger and c.hunger.current<=20
            and age and age:IsFresh() and food and food:GetHunger(a)>0 and food:GetHealth(a)>=0
            and c.sanity and c.sanity.current+food:GetSanity(a)*c.eater.sanityabsorption>0
    end
    local function edible_for(a,item)
        local eater=a.components.eater
        return eater and item:IsValid() and (not RAW_CAPS[item.prefab] or emergency_blue(a,item)) and item.components.edible and not eater.eatwholestack
            and eater:CanEat(item) and eater:PrefersToEat(item)
    end
    -- Raw birchnuts and roasted birchnuts have different diet tags.
    -- Check the SEEDS diet before spending a nut, then check the actual
    -- native product again before eating it.
    function A.can_roast_acorn(a)
        local eater=a.components.eater
        local seed=G.FOODTYPE and G.FOODTYPE.SEEDS
        if not seed or not eater or eater.preferseatingtags or eater.eatwholestack then return false end
        local function accepts(diet)
            for _,entry in ipairs(diet or {}) do
                if entry==seed then return true end
                if type(entry)=="table" then
                    for _,food in ipairs(entry.types or {}) do
                        if food==seed then return true end
                    end
                end
            end
            return false
        end
        return accepts(eater.caneat) and accepts(eater.preferseating)
    end
    function A.foods(a)
        local eater=a.components.eater
        if not eater then return nil end
        local foods={}
        local memory=a.components.foodmemory
        for _,item in ipairs(a.components.inventory:FindItems(function(i) return edible_for(a,i) end)) do
            local edible=item.components.edible
            local multiplier=memory and memory:GetFoodMultiplier(item.prefab) or 1
            local effects=(edible.healthvalue>=0 and edible.sanityvalue>=0) or eater:DoFoodEffects(item)
            local age=item.components.perishable
            local fresh_days
            if age and age.perishtime and age.perishremainingtime and G.TUNING
                    and G.TUNING.PERISH_FRESH and (G.TUNING.TOTAL_DAY_TIME or 0)>0 then
                fresh_days=math.max(0,age.perishremainingtime-age.perishtime*G.TUNING.PERISH_FRESH)
                    /G.TUNING.TOTAL_DAY_TIME
            end
            foods[#foods+1]={guid=item.GUID,prefab=item.prefab,base_fresh_days=fresh_days,
                freshness_ratio=age and age.GetPercent and age:GetPercent() or nil,
                freshness=age and age.IsFresh and age.IsStale and (age:IsFresh() and "fresh" or age:IsStale() and "stale" or "spoiled") or nil,
                count=item.components.stackable and item.components.stackable:StackSize() or 1,
                hunger_delta=a.components.hunger and edible:GetHunger(a)*multiplier*eater.hungerabsorption or 0,
                sanity_delta=a.components.sanity and (edible.sanityvalue>=0 or effects)
                    and edible:GetSanity(a)*multiplier*eater.sanityabsorption or 0,
                health_delta=a.components.health and (edible.healthvalue>=0 or effects)
                    and edible:GetHealth(a)*multiplier*eater.healthabsorption or 0}
        end
        return foods
    end
    function A.healers(a)
        local healers={}
        for _,item in ipairs(a.components.inventory:FindItems(function(i)
            return i:IsValid() and i.components and i.components.healer~=nil
        end)) do
            healers[#healers+1]={guid=item.GUID,prefab=item.prefab,
                count=item.components.stackable and item.components.stackable:StackSize() or 1,
                health_delta=item.components.healer.health or 0}
        end
        return healers
    end
    function A.thermal(a)
        local stones={}
        for _,item in ipairs(a.components.inventory:FindItems(function(i)
            return i:IsValid() and i.prefab=="heatrock"
        end)) do
            local c=item.components or {}
            local t=c.temperature and c.temperature.GetCurrent and c.temperature:GetCurrent() or nil
            t=type(t)=="number" and math.floor(t*100+0.5)/100 or nil
            local rng=item.currentTempRange or item.currenttempRange
            local dur=c.fueled and c.fueled.GetPercent and c.fueled:GetPercent() or nil
            dur=type(dur)=="number" and math.floor(dur*100+0.5)/100 or nil
            stones[#stones+1]={guid=item.GUID,prefab="heatrock",temperature=t,range=rng,durability=dur}
        end
        local winter_ins,summer_ins,wp=0,0,0
        local inv=a.components.inventory
        for _,slot in pairs(G.EQUIPSLOTS or {}) do
            local eq=inv and inv:GetEquippedItem(slot)
            if eq and eq:IsValid() then
                local c=eq.components or {}
                if c.insulator and c.insulator.GetInsulation then
                    local ins,ins_t=c.insulator:GetInsulation()
                    if type(ins)=="number" and ins>0 then
                        if (G.SEASONS and ins_t==G.SEASONS.SUMMER) or tostring(ins_t):lower()=="summer" then
                            summer_ins=summer_ins+ins
                        else
                            winter_ins=winter_ins+ins
                        end
                    end
                end
                if c.waterproofer and c.waterproofer.GetEffectiveness then
                    local eff=c.waterproofer:GetEffectiveness()
                    if type(eff)=="number" and eff>0 then wp=wp+eff end
                end
            end
        end
        return {stones=stones,winter_insulation=winter_ins,summer_insulation=summer_ins,
            waterproof=math.min(1,math.floor(wp*100+0.5)/100)}
    end
    local function healthy(item)
        local c=item.components
        return (not c.finiteuses or c.finiteuses:GetPercent()>0)
            and (not c.fueled or c.fueled:GetPercent()>0)
            and (not c.armor or c.armor:GetPercent()>0)
            and (not c.perishable or not c.perishable:IsSpoiled())
    end
    local function combat_target_valid(a,e,radius)
        if not e or not e:IsValid() or e==a or e:HasTag("INLIMBO") or e:HasTag("player")
            or e:HasTag("playerghost") or e:HasTag("companion") or e:HasTag("wall")
            or NON_COMBAT_ALLY[e.prefab] or e._jev_companion_owner~=nil then return false end
        local c=e.components or {}
        if not c.combat or not c.health or c.health:IsDead() then return false end
        if E.distance(a,e)>(radius or 20) then return false end
        if E.passive_shadow and E.passive_shadow(a,e) then return false end
        return a.components.combat and a.components.combat:CanTarget(e) or false
    end
    function A.enemies(a,owner,entities)
        local rows={}
        local radius=E.scan_radius or 20
        for _,e in ipairs(entities or {}) do
            if combat_target_valid(a,e,radius) then
                local c=e.components or {}
                local tb=c.combat.target==a
                local to=owner~=nil and c.combat.target==owner
                local hostile=tb or to or e:HasTag("hostile") or e:HasTag("monster")
                local ex,ez=position(e)
                rows[#rows+1]={guid=e.GUID,prefab=e.prefab,
                    health=math.floor((c.health.currenthealth or 0)+0.5),
                    health_max=math.floor((c.health.maxhealth or 0)+0.5),
                    distance=math.floor(E.distance(a,e)*100+0.5)/100,
                    x=math.floor(ex*100+0.5)/100,z=math.floor(ez*100+0.5)/100,
                    hostile=hostile,targeting_buddy=tb,targeting_owner=to,
                    calm_herd=e.prefab=="beefalo" and not c.combat.target and not e:HasTag("scarytoprey")
                        and not e:HasTag("aggro") or nil}
            end
        end
        table.sort(rows,function(l,r)
            local lp=(l.targeting_owner and 3 or 0)+(l.targeting_buddy and 2 or 0)+(l.hostile and 1 or 0)
            local rp=(r.targeting_owner and 3 or 0)+(r.targeting_buddy and 2 or 0)+(r.hostile and 1 or 0)
            if lp~=rp then return lp>rp end
            return l.distance<r.distance
        end)
        while #rows>12 do table.remove(rows) end
        return rows
    end
    local function can_equip(a,item)
        local equip=item.components.equippable
        return equip and healthy(item) and not equip:IsRestricted(a)
    end
    local function supports_work(item,kind)
        return G.ACTIONS[kind] and item.components.tool and item.components.tool:CanDoAction(G.ACTIONS[kind])
    end
    function A.work_tools(a)
        local inv=a.components.inventory
        local held=inv:GetEquippedItem(G.EQUIPSLOTS.HANDS)
        local tools=inv:FindItems(function(item)
            return item:IsValid() and item.components.tool and (item==held and healthy(item)
                or item.components.equippable and item.components.equippable.equipslot==G.EQUIPSLOTS.HANDS and can_equip(a,item))
        end)
        local kinds={}
        for _,tool in ipairs(tools) do
            for _,kind in ipairs(WORK_ACTIONS) do
                if supports_work(tool,kind) then kinds[kind]=true end
            end
        end
        return kinds
    end
    local Bell=require("jev_beefalo_bell")
    local function host_party(a) return Bell.host_party(G,a) end
    -- Offer only remote, isolated pig houses or pig heads to the managed host.
    -- Never infer permission to dismantle from a general request for materials.
    local function field_house(a,e)
        local home=a._jev_companion_places and a._jev_companion_places.home
        if (e.prefab~="pighouse" and e.prefab~="pighead") or e._jev_player_house or not home or not home.x or not home.z
            or not host_party(a)
            or not E.is_host_manager or not E.is_host_manager(a)
            or not G.TheWorld.state.isday or not G.TheSim then return false end
        local x,z=position(e)
        if (x-home.x)^2+(z-home.z)^2<40^2 then return false end
        for _,other in ipairs(G.TheSim:FindEntities(x,0,z,12,nil,{"INLIMBO","FX"})) do
            -- Wild pig heads occur in a group around a touch stone. Other heads
            -- in that group do not turn the site into a player settlement.
            local wild_peer=e.prefab=="pighead" and other.prefab=="pighead" and not other._jev_player_house
            if other~=e and other~=a and ((other:HasTag("structure") and not wild_peer) or other.prefab=="pigking"
                or other.prefab=="pigman" or other:HasTag("player") or other:HasTag("hostile")) then
                return false
            end
        end
        return true
    end
    function A.work_target(a,guid)
        local e=G.Ents[guid]
        if not usable(a,e,E.resource_radius) or e:HasTag("stump") then return end
        local burnt=e:HasTag("burnt")
        if burnt and not TREES[e.prefab] then return end
        local w=e.components.workable
        if not w or not w:CanBeWorked() or w:GetWorkLeft()<=0 then return end
        local kind,products
        if TREES[e.prefab] and w:GetWorkAction()==G.ACTIONS.CHOP then
            kind,products="CHOP",burnt and {"charcoal"} or TREES[e.prefab]
            if not burnt and e.prefab=="deciduoustree" then
                -- Birch loot changes with growth and leaf loss. Never promise chance drops.
                local drops=e.components.lootdropper and e.components.lootdropper.loot
                products={"log"}
                for _,item in ipairs(drops or {}) do
                    if item=="acorn" then products=TREES[e.prefab];break end
                end
            end
        elseif not burnt and ROCKS[e.prefab] and w:GetWorkAction()==G.ACTIONS.MINE then kind,products="MINE",ROCKS[e.prefab]
        elseif not burnt and G.ACTIONS.HAMMER and w:GetWorkAction()==G.ACTIONS.HAMMER and field_house(a,e) then
            kind,products="HAMMER",{"pigskin"}
        elseif not burnt and DIGGABLES[e.prefab] and w:GetWorkAction()==G.ACTIONS.DIG then kind,products="DIG",DIGGABLES[e.prefab] end
        if not kind then return end
        local x,z=position(e)
        local stage=e.components.growable and e.components.growable.stage or nil
        return {guid=e.GUID,prefab=e.prefab,work=kind,products=products,remaining=w:GetWorkLeft(),stage=stage,distance=E.distance(a,e),x=x,z=z,
            wild_ready=kind=="DIG" and Nursery.wild(e) or nil}
    end
    local WATHGRITHR_RECIPES={
        "tent","spear_wathgrithr","wathgrithrhat","birdcage","papyrus","featherpencil","razor",
        "wathgrithr_improvedhat","wathgrithr_shield","spear_wathgrithr_lightning","saddle_wathgrithr",
        "battlesong_container","battlesong_durability","battlesong_healthgain","battlesong_sanitygain",
        "battlesong_sanityaura","battlesong_instant_taunt","battlesong_instant_panic",
    }
    local WATHGRITHR_PINNED={trap=true}
    for _,v in ipairs(DEFAULT_RECIPES) do WATHGRITHR_PINNED[v]=true end
    for _,v in ipairs(WATHGRITHR_RECIPES) do WATHGRITHR_PINNED[v]=true end
    local function watch(a,id)
        local ids=a._jev_companion_recipes
        if not ids then
            ids={}
            a._jev_companion_recipes=ids
            for _,v in ipairs(DEFAULT_RECIPES) do
                if a.prefab~="wathgrithr" or v~="tent" then ids[#ids+1]=v end
            end
            ids[#ids+1]="trap"
            if a.prefab=="wathgrithr" then
                for _,v in ipairs(WATHGRITHR_RECIPES) do ids[#ids+1]=v end
            end
        end
        for i,v in ipairs(ids) do if v==id then table.remove(ids,i);break end end
        ids[#ids+1]=id
        if a.prefab=="wathgrithr" then
            if #ids>64 then
                for i,v in ipairs(ids) do
                    if not WATHGRITHR_PINNED[v] then table.remove(ids,i);break end
                end
            end
        elseif #ids>48 then table.remove(ids,1) end
    end
    local function prototype(builder,recipe,trees)
        return builder:CanLearn(recipe.name) and G.CanPrototypeRecipe(recipe.level,trees or builder.accessible_tech_trees)
    end
    local function read_recipe(a,id)
        local builder=a.components.builder
        local recipe=identifier(id) and G.GetValidRecipe and G.GetValidRecipe(id)
        if not recipe or not builder then return end
        local supported=type(recipe.product)=="string" and type(recipe.numtogive or 1)=="number"
            and (recipe.numtogive or 1)>0 and (recipe.numtogive or 1)<=100 and (recipe.numtogive or 1)%1==0
        local reason=not supported and "dynamic_product_or_output" or nil
        if #(recipe.character_ingredients or {})>0 or #(recipe.tech_ingredients or {})>0 then supported=false;reason="special_ingredients_not_supported" end
        if recipe.unlocks_from_skin or recipe.manufactured then supported=false;reason="special_recipe_not_supported" end
        if recipe.placer and recipe.build_mode and G.BUILDMODE and recipe.build_mode~=G.BUILDMODE.LAND then supported=false;reason="special_placement_not_supported" end
        local known=builder:KnowsRecipe(recipe)==true
        local canproto=not known and prototype(builder,recipe)==true
        local buffered=builder:IsBuildBuffered(id)==true
        local ingredients=builder:HasIngredients(recipe)==true
        local product=type(recipe.product)=="string" and recipe.product or id
        local row={recipe_id=id,product=product,name=((G.STRINGS or {}).NAMES or {})[string.upper(product)] or id,
            output_count=type(recipe.numtogive)=="number" and recipe.numtogive or 1,placement=recipe.placer~=nil,supported=supported,known=known,
            can_prototype=canproto,has_ingredients=ingredients,buffered=buffered,ingredients={},technology={},legacy=false}
        for name,value in pairs(recipe.level or {}) do if value~=0 then row.technology[name]=value end end
        for _,ing in ipairs(recipe.ingredients or {}) do
            local amount=math.max(1,(G.RoundBiasedUp or math.ceil)(ing.amount*(builder.ingredientmod or 1)))
            local count=E.count(a,ing.type)
            row.ingredients[#row.ingredients+1]={prefab=ing.type,count=amount,carried=count,missing=math.max(0,amount-count)}
        end
        row.ready=supported and (buffered or (known or canproto) and ingredients)
        row.reason=reason or (not known and not canproto and not buffered and "technology_or_unlock_required")
            or (not ingredients and not buffered and "ingredients_missing") or "ready"
        return row,recipe
    end
    function A.recipe(a,id)
        local ok,row,recipe=pcall(read_recipe,a,id)
        if ok then return row,recipe end
        return {recipe_id=id,product=id,supported=false,ready=false,reason="recipe_metadata_unavailable"}
    end
    function A.query(a,args)
        local query=args.query or "";local offset=args.offset or 0;local limit=args.limit or 12
        if type(query)~="string" or #query>300 or not finite(offset) or offset<0 or offset%1~=0
            or not finite(limit) or limit<1 or limit>24 or limit%1~=0 or args.recipe_id~=nil and not identifier(args.recipe_id) then return nil,"invalid_recipe_query" end
        local ids={};query=query:lower()
        for id,recipe in pairs(G.AllRecipes or {}) do
            local name=((G.STRINGS or {}).NAMES or {})[string.upper(type(recipe.product)=="string" and recipe.product or id)] or ""
            if (not args.recipe_id or id==args.recipe_id) and (query=="" or id:lower():find(query,1,true)
                or tostring(recipe.product):lower():find(query,1,true) or name:lower():find(query,1,true)) then ids[#ids+1]=id end
        end
        table.sort(ids);local rows={};local bytes=0;local cursor=offset
        for i=offset+1,math.min(#ids,offset+limit) do
            local row=A.recipe(a,ids[i])
            if row then
                local cost=E.encoded_size and E.encoded_size(row) or 0
                if cost>16000 then row={recipe_id=ids[i],supported=false,ready=false,reason="recipe_payload_too_large"};cost=200 end
                if bytes+cost>16000 then break end
                bytes=bytes+cost;rows[#rows+1]=row;watch(a,ids[i])
            end
            cursor=i
        end
        return {total=#ids,offset=offset,next_offset=cursor<#ids and cursor or nil,recipes=rows}
    end
    local function site(a,recipe,args)
        local cx,cz=args.x,args.z
        if not finite(cx) or not finite(cz) or not E.valid_point(a,cx,cz,12) then return end
        local radius=args.radius or 6
        if not finite(radius) or radius<2 or radius>8 then return end
        local function try(x,z)
            local p=G.Vector3(x,0,z)
            if E.valid_point(a,x,z,20) and G.TheWorld.Map:CanDeployRecipeAtPoint(p,recipe,0,a) then
                local clear=true
                for _,e in ipairs(G.TheSim:FindEntities(x,0,z,4,nil,{"INLIMBO","FX","DECOR"})) do
                    local ex,ez=position(e)
                    local parent=e.entity and e.entity:GetParent()
                    local safe_pit=e.prefab=="firepit" or e.prefab=="coldfirepit"
                        or (parent and (parent.prefab=="firepit" or parent.prefab=="coldfirepit"))
                    if (not safe_pit and (e:HasTag("fire") or ((e.components or {}).burnable and e.components.burnable:IsBurning())))
                        or ((recipe.product=="campfire" or recipe.product=="firepit") and TREES[e.prefab] and (ex-x)^2+(ez-z)^2<16) then clear=false;break end
                end
                if clear then return p end
            end
        end
        local ranked=Buildings.candidates(G,E,a,recipe.product,cx,cz,radius)
        if ranked then
            for _,candidate in ipairs(ranked) do
                local point=try(candidate.x,candidate.z)
                if point then return point end
            end
            return
        end
        -- Temporary campfires and non-camp recipes retain the original placement order.
        for _,distance in ipairs({2,2.5,3,4,5,6,7,8}) do
            if distance<=radius then for n=0,11 do
                local point=try(cx+math.cos(n*math.pi/6)*distance,cz+math.sin(n*math.pi/6)*distance)
                if point then return point end
            end end
        end
    end
    local function push(a,q,action)
        if action.AddSuccessAction then action:AddSuccessAction(function() q.native_succeeded=true end) end
        if action.AddFailAction then action:AddFailAction(function() q.native_failure="native_action_failed" end) end
        a.components.locomotor:PushAction(action,true)
        return true
    end
    local bell=Bell.new(G,E,push)
    A.bell_scan=bell.scan
    local sister=require("jev_sister_commands").new(G,E,push,combat_target_valid)
    A.sister_scan=sister.scan
    local function strike(a,e)
        local act=G.BufferedAction(a,e,G.ACTIONS.ATTACK)
        if e.prefab=="beefalo" then
            act.validfn=function() return bell.can_attack(a,e) end
        end
        return act
    end
    local roast_meat={meat="cookedmeat",smallmeat="cookedsmallmeat",froglegs="froglegs_cooked",drumstick="drumstick_cooked",
        pondfish="fishmeat_small_cooked",fishmeat_small="fishmeat_small_cooked"}
    local optional_roast={plantmeat="plantmeat_cooked",monstermeat="cookedmonstermeat",potato="potato_cooked",tomato="tomato_cooked"}
    local function managed_host(a,r)
        local slot=a._jev_companion_slot
        return r.is_self and r.host_return and not r.lease_expired and a==r.buddy and a==r.player
            and slot and slot.host_manager and E.is_host_manager and E.is_host_manager(a)
    end
    local guard_meals={meatballs=true,perogies=true,baconeggs=true,bonestew=true,
        honeyham=true,honeynuggets=true,frogglebunwich=true,talleggs=true}
    local function eat(a,q,r)
        local args=q.args
        if args.container_guid~=nil then return false,"invalid_food_target" end
        local receipt,reason=Storage.item_receipt(r,args,"eat")
        if not receipt then return false,reason end
        q.receipt=receipt
        if receipt.count>=args.total_count then q.eat_complete=true;return true end
        local raw_blue=args.prefab=="blue_cap" and not args.roast_nearby and args.total_count==1
        local cap=not raw_blue and (args.prefab=="blue_cap" or args.prefab=="green_cap")
        local nut=args.prefab=="acorn" and not q.cooked
        if nut and (not A.can_roast_acorn(a) or args.roast_nearby~=true or args.total_count~=1) then
            return false,"food_not_carried_or_inedible"
        end
        local recovery=cap or args.prefab=="blue_cap_cooked" or args.prefab=="green_cap_cooked"
        local function safe_cap(i)
            local c=a.components
            return c.health and c.health.currenthealth>30 and c.sanity and i:IsValid()
                and i.components.perishable and i.components.perishable:IsFresh()
        end
        if cap and (a.prefab~="wickerbottom" or args.roast_nearby~=true or args.total_count~=1) then
            return false,"raw_cap_forbidden"
        end
        local item=a.components.inventory:FindItems(function(i)
            return i.prefab==(q.cooked or args.prefab) and (not recovery or safe_cap(i))
                and ((cap and not q.cooked) or (nut and i:IsValid() and i.components.cookable
                    and i.components.cookable.product=="acorn_cooked") or (not nut and edible_for(a,i)))
        end)[1]
        if not item then return false,"food_not_carried_or_inedible" end
        -- One native cook, then a distinct native eat. Only eating earns a receipt.
        local preferred=optional_roast[item.prefab]
        local managed=not r.is_self or managed_host(a,r)
        local potato=managed and not q.cooked and item.prefab=="potato"
        if (args.roast_nearby==true or potato) and managed and not q.cooked and args.total_count==1
            and (nut or cap or preferred or item.prefab=="carrot" or item.prefab=="berries" or item.prefab=="berries_juicy" or roast_meat[item.prefab])
            and (nut or preferred or roast_meat[item.prefab] or cap or a.components.hunger.current>20) then
            -- Native COOK removes one ingredient before returning its product.
            -- A lone ingredient frees its own main-pack slot even at capacity.
            local inv=a.components.inventory
            local function room()
                return has_space(inv) or (inv.GetItemSlot and inv:GetItemSlot(item)
                    and (not item.components.stackable or item.components.stackable:StackSize()==1))
            end
            if not room() and (nut or cap or roast_meat[item.prefab] or
                (args.roast_nearby and (potato or item.prefab=="tomato"))) then
                return false,"inventory_full"
            end
            local pits=A.fire_scan(a,nearby(a,3),3)
            local own=a._jev_cooking_fire and G.Ents[a._jev_cooking_fire]
            if own and own:IsValid() and not own:HasTag("INLIMBO") then table.insert(pits,1,own) end
            for _,pit in ipairs(pits) do
                local function ready()
                    return room() and pit:IsValid() and E.distance(a,pit)<=3 and pit.components.cooker
                        and pit.components.cooker:CanCook(item,a)
                end
                if (pit.prefab=="firepit" or pit.prefab=="campfire") and ready() then
                    local cook=G.BufferedAction(a,pit,G.ACTIONS.COOK,item)
                    cook.validfn=function() return item:IsValid() and carried(a,item.GUID)==item and ready() end
                    local product=roast_meat[args.prefab] or preferred or args.prefab.."_cooked"
                    cook:AddSuccessAction(function() q.cooked=product end)
                    q.roasting=true
                    return push(a,q,cook)
                end
            end
        end
        -- A raw monster meat fallback costs health and sanity. An order to
        -- roast must not silently eat it if the cooker disappears.
        if args.roast_nearby and (item.prefab=="monstermeat" or item.prefab=="tomato" or potato) then
            return false,"need_lit_fire"
        end
        -- Keep the original starvation rescue. A meat-only companion may
        -- take a single earlier bite if the sanity cost is affordable.
        local emergency=false
        if potato then
            -- Only a single fresh potato can justify the raw health cost in a food emergency.
            local function rescue()
                local c=a.components
                return args.total_count==1 and c.hunger and finite(c.hunger.current) and c.hunger.current<=15
                    and c.health and finite(c.health.currenthealth) and c.health.currenthealth>3
                    and item.components.perishable and item.components.perishable:IsFresh()
            end
            if not rescue() then return false,"need_lit_fire" end
            emergency=rescue
        end
        if args.roast_nearby and roast_meat[item.prefab] then
            local function can_eat_now()
                local c=item.components
                local h,s=a.components.hunger,a.components.sanity
                if not h or not finite(h.current) then return false end
                if h.current>0 then
                    if a.prefab~="wathgrithr" or r.is_self or not finite(h.max) or h.max<=0
                        or h.current>0.15*h.max or not s or not finite(s.current)
                        or not finite(s.max) or s.max<=0 or not c.edible or not c.edible.GetSanity
                        or not a.components.eater or not finite(a.components.eater.sanityabsorption) then return false end
                    local delta=c.edible:GetSanity(a)*a.components.eater.sanityabsorption
                    local reserve=h.current<=0.05*h.max and 0.15 or 0.30
                    if not finite(delta) or s.current+math.min(0,delta)<reserve*s.max then return false end
                end
                return args.total_count==1 and not q.cooked and (not r.is_self or managed_host(a,r))
                    and c.perishable and c.perishable:IsFresh()
                    and c.edible:GetHunger(a)>0 and c.edible:GetHealth(a)>=0
            end
            if not can_eat_now() then return false,"need_lit_fire" end
            emergency=can_eat_now
        end
        if nut or (RAW_CAPS[item.prefab] and not raw_blue) then return false,"need_lit_fire" end
        local action=G.BufferedAction(a,nil,G.ACTIONS.EAT,item)
        local hunger=a.components.hunger
        local before=hunger and hunger.current
        local sanity_before=recovery and a.components.sanity.current
        action.validfn=function() return carried(a,item.GUID)==item and edible_for(a,item) and (not recovery or safe_cap(item))
            and (not emergency or emergency()) end
        action:AddSuccessAction(function()
            if recovery and a.components.sanity.current<=sanity_before then
                q.native_failure="meal_no_sanity_gain"
                return
            end
            if not recovery and (q.cooked or emergency or raw_blue) and before and hunger.current<=before then
                q.native_failure="meal_no_hunger_gain"
                return
            end
            q.eaten_prefab=q.cooked or args.prefab
            Storage.record_items(r,q,1)
            -- A cooking plan, another actor's meal or a replayed receipt is not a meal here.
            if a.prefab=="wathgrithr" and guard_meals[args.prefab] and before and hunger.current>before then
                a._jev_guard_fed=true
            end
            q.eat_complete=true
        end)
        return push(a,q,action)
    end
    local function heal(a,q,r)
        local args=q.args
        if args.container_guid~=nil then return false,"invalid_heal_target" end
        local receipt,reason=Storage.item_receipt(r,args,"heal")
        if not receipt then return false,reason end
        q.receipt=receipt
        if receipt.count>=args.total_count then q.heal_complete=true;return true end
        local item=a.components.inventory:FindItems(function(i)
            return i:IsValid() and i.prefab==args.prefab and i.components and i.components.healer~=nil
        end)[1]
        if not item then return false,"healer_not_carried" end
        local action=G.BufferedAction(a,a,G.ACTIONS.HEAL,item)
        action.validfn=function() return carried(a,item.GUID)==item and not E.dead(a) end
        action:AddSuccessAction(function()
            Storage.record_items(r,q,1)
            q.heal_complete=true
        end)
        return push(a,q,action)
    end
    local function refuel(a,q,r)
        local args=q.args
        if type(args.building_id)~="string" or not FUEL_PREFABS[args.fuel_prefab] then return false,"invalid_refuel_args" end
        local target,reason
        if E.place_target then target,reason=E.place_target(a,args.building_id) end
        if not target then return false,reason or "refuel_target_missing" end
        if not FIRE_PREFABS[target.prefab] then return false,"refuel_unsupported_structure" end
        if E.distance(a,target)>4 then return false,"refuel_target_too_far" end
        local receipt,rreason=Storage.item_receipt(r,{prefab=args.fuel_prefab,total_count=args.total_count,task_key=args.task_key},"refuel")
        if not receipt then return false,rreason end
        q.receipt=receipt
        if receipt.count>=args.total_count then q.refuel_complete=true;return true end
        local found=a.components.inventory:FindItems(function(i)
            return i:IsValid() and i.prefab==args.fuel_prefab and i.components.fuel~=nil
        end)
        if #found==0 then return false,"fuel_not_carried" end
        local item
        for _,cand in ipairs(found) do
            if not target.components.fueled or target.components.fueled:CanAcceptFuelItem(cand) then item=cand;break end
        end
        if not item then return false,"fuel_incompatible" end
        local fuel_action=(item.GetIsWet and item:GetIsWet() and G.ACTIONS.ADDWETFUEL) or G.ACTIONS.ADDFUEL
        local action=G.BufferedAction(a,target,fuel_action,item)
        action.distance=3.5
        action.validfn=function() return target:IsValid() and carried(a,item.GUID)==item end
        action:AddSuccessAction(function()
            Storage.record_items(r,q,1)
            q.refuel_complete=true
        end)
        return push(a,q,action)
    end
    -- Campfires are not necessarily tagged "structure". A small tag query
    -- supplements the generic scan only when the actor actually needs heat.
    function A.fire_scan(a,entities,radius)
        local seen={}
        for _,v in ipairs(entities) do
            if FIRE_PREFABS[v.prefab] then seen[v.GUID]=true end
        end
        local x,z=position(a)
        for _,v in ipairs(G.TheSim:FindEntities(x,0,z,radius,{"campfire"},{"INLIMBO"})) do
            if FIRE_PREFABS[v.prefab] and not is_burnt(v) and not seen[v.GUID] and v:IsValid() and E.distance(a,v)<=radius then
                entities[#entities+1]=v
                seen[v.GUID]=true
            end
        end
        return entities
    end
    -- Snapshot at the current burn rate. Weather and equipment can change it.
    local function burn_seconds(f)
        if not f or type(f.currentfuel)~="number" then return nil end
        local mods=f.rate_modifiers
        local rate=(f.rate or 1)*(mods and mods.Get and mods:Get() or 1)
        if rate>0 then return math.max(0,math.floor(f.currentfuel/rate)) end
    end
    function A.refueling(a,entities)
        local targets={}
        for _,e in ipairs(entities or {}) do
            if e and e:IsValid() and FIRE_PREFABS[e.prefab] and not e:HasTag("INLIMBO") and not is_burnt(e) then
                local fueled=e.components and e.components.fueled
                local percent=fueled and fueled.GetPercent and fueled:GetPercent() or nil
                local section=fueled and fueled.GetCurrentSection and fueled:GetCurrentSection() or nil
                local lit=(fueled and fueled.IsEmpty and not fueled:IsEmpty()) or e:HasTag("fire") or false
                local fx,fz=position(e)
                targets[#targets+1]={building_id="building:"..tostring(e.GUID),guid=e.GUID,prefab=e.prefab,
                    x=fx,z=fz,
                    distance=E.distance(a,e),is_cold=(e.prefab=="coldfire" or e.prefab=="coldfirepit"),
                    lit=lit,fuel_percent=percent,burn_seconds=burn_seconds(fueled),fire_section=section,fire_data_source="server_fueled"}
            end
        end
        return {available=true,ratio_available=true,targets=targets}
    end
    -- The local scheduler checks the roster and stock before every ignition.
    local function woodland_charcoal(a)
        local slot=a._jev_companion_slot
        local state=G.TheWorld and G.TheWorld.state
        if E.wicker_squad and slot and state and state.season=="autumn"
            and not state.israining and not state.issnowing then
            if slot.host_manager then
                return slot.id=="buddy2" and a.prefab=="wickerbottom" and E.is_host_manager and E.is_host_manager(a)
            end
            if a._jev_companion_owner~=nil and (slot.id=="buddy1" or slot.id=="buddy3" or slot.id=="buddy4") then
                return true
            end
        end
        return state and state.season=="autumn" and not state.israining and not state.issnowing
            and slot and ((slot.id=="buddy3" and a.prefab=="winona" and a._jev_companion_owner~=nil)
            or (slot.host_manager==true and ((slot.id=="buddy1" and a.prefab=="wendy")
                or (slot.id=="buddy2" and a.prefab=="wickerbottom"))
            and a.userid and a.userid~="" and a._jev_companion_owner==a.userid
            and E.is_host_manager and E.is_host_manager(a)))
    end
    local function wild_fuel(e)
        return IGNITE_TREES[e.prefab] or e.prefab=="grass" or e.prefab=="sapling"
            or e.prefab=="sapling_moon" or e.prefab=="flower" or e.prefab=="fern"
    end
    function A.camp_work(a,entities)
        local woodland=woodland_charcoal(a)
        local fixtures,trees,barren_plants={},{},{}
        for _,e in ipairs(entities or {}) do
            if e and e:IsValid() and not e:HasTag("INLIMBO") then
                if e.prefab=="cookpot" then
                    local c=e.components and e.components.container
                    local stewer=e.components and e.components.stewer
                    local phase="closed"
                    if e:HasTag("burnt") then phase="burnt"
                    elseif stewer and stewer:IsDone() or e:HasTag("donecooking") then phase="ready"
                    elseif stewer and stewer:IsCooking() or (c and c.canbeopened==false) then phase="unavailable"
                    elseif c and c:IsOpenedBy(a) then phase="open" end
                    local items={}
                    local known=phase~="burnt" and phase~="unavailable" and c~=nil and not c:IsOpenedByOthers(a)
                    if known then
                        for slot=1,(c.numslots or 4) do
                            local item=(c.slots or {})[slot]
                            if item and item:IsValid() then
                                local stack=item.components.stackable
                                items[#items+1]={slot=slot,guid=item.GUID,prefab=item.prefab,count=stack and stack:StackSize() or 1}
                            end
                        end
                    end
                    if a.prefab=="wathgrithr" and stewer and phase~="burnt" then
                        a._jev_guard_pot=e.GUID
                    end
                    fixtures[#fixtures+1]={building_id="building:"..tostring(e.GUID),guid=e.GUID,prefab="cookpot",
                        phase=phase,contents_known=known,items=items,product=stewer and stewer.product or nil}
                elseif e.prefab=="meatrack" and not e:HasTag("burnt") then
                    local dryer=e.components and e.components.dryer
                    local rack=e.components and e.components.dryingrack
                    local c=e.components and e.components.container
                    local phase,product="unavailable",nil
                    if dryer then
                        if dryer:IsDone() then phase="ready";product=dryer.product
                        elseif dryer:IsDrying() then phase="drying";product=dryer.product
                        else phase="empty" end
                    elseif rack and c then
                        local has_dried,has_item,free_slot=false,false,false
                        for slot=1,(c.numslots or 3) do
                            local it=(c.slots or {})[slot]
                            if it and it:IsValid() then
                                has_item=true
                                if tostring(it.prefab):find("_dried",1,true) then has_dried=true;product=it.prefab end
                            else
                                free_slot=true
                            end
                        end
                        if has_dried then phase="ready"
                        elseif free_slot then phase="empty"
                        elseif has_item then phase="drying" end
                    end
                    fixtures[#fixtures+1]={building_id="building:"..tostring(e.GUID),guid=e.GUID,prefab="meatrack",
                        phase=phase,product=product}
                elseif e.components and e.components.pickable and e.components.pickable.IsBarren and e.components.pickable:IsBarren()
                    and not e:HasTag("burnt") and E.distance(a,e)<=18 and #barren_plants<16 then
                    local ex,ez=position(e)
                    barren_plants[#barren_plants+1]={guid=e.GUID,prefab=e.prefab,distance=E.distance(a,e),x=ex,z=ez}
                elseif (IGNITE_TREES[e.prefab] or (TREES[e.prefab] and (e:HasTag("burnt") or e:HasTag("fire") or (e.components.burnable and e.components.burnable:IsBurning()))))
                    and not e:HasTag("stump") and not e:HasTag("monster") and not e:HasTag("plantcreature") and E.distance(a,e)<=15 then
                    local dist=E.distance(a,e)
                    local status,unsafe_reason="ignitable",nil
                    if e:HasTag("burnt") then status="burnt"
                    elseif e.components.burnable and e.components.burnable:IsBurning() or e:HasTag("fire") then status="burning"
                    elseif not IGNITE_TREES[e.prefab] then status=nil
                    else
                        local tx,tz=position(e)
                        local spring_mod=1
                        if G.TheWorld and G.TheWorld.state and G.TheWorld.state.isspring then
                            local f=G.TUNING and G.TUNING.SPRING_FIRE_RANGE_MOD
                            if type(f)=="number" and f>1 and f<math.huge then spring_mod=f end
                        end
                        local struct_r=woodland and 12 or 7.5*spring_mod
                        local tree_r=4.5*spring_mod
                        local player_r=8
                        for _,other in ipairs(G.TheSim:FindEntities(tx,0,tz,math.max(struct_r,8),nil,{"INLIMBO","FX","DECOR"})) do
                            if other~=e and other~=a and other:IsValid() then
                                local ox,oz=position(other)
                                local od=math.sqrt((ox-tx)^2+(oz-tz)^2)
                                if other:HasTag("structure") then
                                    status,unsafe_reason="unsafe","near_structure";break
                                elseif other:HasTag("player") and od<=player_r then
                                    status,unsafe_reason="unsafe","near_player";break
                                elseif woodland and od<=8 and other:HasTag("fire") then
                                    status,unsafe_reason="unsafe","near_fire";break
                                elseif not woodland and IGNITE_TREES[other.prefab] and od<=tree_r then
                                    status,unsafe_reason="unsafe","near_tree";break
                                elseif od<=8 and other.components and other.components.burnable
                                        and not (woodland and wild_fuel(other)) then
                                    status,unsafe_reason="unsafe","near_fuel";break
                                end
                            end
                        end
                    end
                    if status then
                        local ex,ez=position(e)
                        trees[#trees+1]={guid=e.GUID,prefab=e.prefab,distance=dist,status=status,
                            unsafe_reason=unsafe_reason,x=ex,z=ez}
                    end
                end
            end
        end
        return {available=true,fixtures=fixtures,trees=trees,barren_plants=barren_plants,meals=MEAL_CATALOG,
                charcoal_scan_radius=8}
    end
    local farm=require("jev_home_farm").new(G,E,push)
    A.farm_scan=farm.scan
    A.shared_storage=farm.shared_storage
    local fishing=require("jev_pond_fishing").new(G,E,push,can_equip)
    A.fishing_scan=fishing.scan
    local function wake_ignite_tree(target)
        -- Sleeping vanilla trees shed burnable. Keep them awake through the
        -- 45s burn even after the companion retreats out of action range.
        if target.entity and target.entity.SetCanSleep then
            target.entity:SetCanSleep(false)
            if target._jev_ignite_sleep_task then target._jev_ignite_sleep_task:Cancel() end
            target._jev_ignite_sleep_task=target:DoTaskInTime(60,function(tree)
                tree._jev_ignite_sleep_task=nil
                if tree:IsValid() and tree.entity and tree.entity.SetCanSleep then tree.entity:SetCanSleep(true) end
            end)
        end
        if not (target.components and target.components.burnable) and type(target.OnEntityWake)=="function" then
            pcall(target.OnEntityWake,target)
        end
    end
    -- Open once per loading session so the real pot owns animation, UI and
    -- closing on StartCooking. An interrupted queue must not lock the pot.
    local function open_pot(a,pot)
        local c=pot.components.container
        local s=pot.components.stewer
        if not c or not s or pot:HasTag("burnt") or c.canbeopened==false
            or c:IsOpenedByOthers(a) or s:IsCooking() or s:IsDone() then return false end
        if not c:IsOpenedBy(a) then
            if not c:CanOpen() then return false end
            c:Open(a)
            if not c:IsOpenedBy(a) then return false end
            local function closed(_,data)
                if data and data.doer and data.doer~=a then return end
                if pot._jev_lid_timer then pot._jev_lid_timer:Cancel() end
                pot._jev_lid_timer=nil
                pot._jev_lid_owner=nil
                pot:RemoveEventCallback("onclose",closed)
            end
            pot._jev_lid_owner=a
            pot:ListenForEvent("onclose",closed)
        end
        if pot._jev_lid_owner==a then
            if pot._jev_lid_timer then pot._jev_lid_timer:Cancel() end
            pot._jev_lid_timer=pot:DoTaskInTime(8,function()
                pot._jev_lid_timer=nil
                if pot.components.container==c and c:IsOpenedBy(a) then c:Close(a) end
            end)
        end
        return not c:IsOpenedByOthers(a)
    end

    function A.start(a,q,r)
        local args=q.args or {};local op=q.op
        if a.sg and a.sg.HasStateTag and (a.sg:HasStateTag("busy") or a.sg:HasStateTag("nointerrupt")) then
            q.deferred=true;return true
        end
        q.deferred=nil
        if op=="farm_plot" then return farm.run(a,q) end
        if op=="abigail_command" then return sister.start(a,q) end
        if op=="beefalo_bell" then return bell.start(a,q) end
        if op=="pond_fish" then return fishing.start(a,q,r) end
        if op=="eat" then
            return eat(a,q,r)
        elseif op=="heal" then
            return heal(a,q,r)
        elseif op=="refuel" then
            return refuel(a,q,r)
        elseif op=="set_home" then
            local ok,info
            if E.set_home then ok,info=E.set_home(a,args.anchor_id) end
            if not ok then return false,info or "set_home_unavailable" end
            q.home_id=info;return true
        elseif op=="cook_load" then
            local target,reason
        if E.place_target then target,reason=E.place_target(a,args.building_id) end
            if not target or target.prefab~="cookpot" then return false,reason or "cookpot_missing" end
            if E.distance(a,target)>4 then return false,"cookpot_too_far" end
            local c=target.components and target.components.container
            if not c or c:IsOpenedByOthers(a) or c.canbeopened==false then return false,"cookpot_busy" end
            local item=a.components.inventory:FindItems(function(i) return i:IsValid() and i.prefab==args.prefab end)[1]
            if not item then return false,"meal_ingredient_missing" end
            local slot
            for s=1,(c.numslots or 4) do
                if not (c.slots or {})[s] and c:CanTakeItemInSlot(item,s) then slot=s;break end
            end
            if not slot then return false,"cookpot_full_or_rejected" end
            if not open_pot(a,target) then return false,"cookpot_busy" end
            if c.slots[slot] or not item:IsValid() or not c:CanTakeItemInSlot(item,slot) then
                return false,"cookpot_full_or_rejected"
            end
            local single=item.components.stackable and item.components.stackable:StackSize()>1 and item.components.stackable:Get(1)
                or a.components.inventory:RemoveItem(item,false)
            if not single then return false,"ingredient_split_failed" end
            if not c:GiveItem(single,slot) then a.components.inventory:GiveItem(single);return false,"cookpot_insert_failed" end
            q.cook_loaded=true;return true
        elseif op=="start_meal" then
            local target,reason
        if E.place_target then target,reason=E.place_target(a,args.building_id) end
            if not target or target.prefab~="cookpot" then return false,reason or "cookpot_missing" end
            if E.distance(a,target)>4 then return false,"cookpot_too_far" end
            local stewer=target.components and target.components.stewer
            if not stewer or not stewer:CanCook() then return false,"cookpot_cannot_cook" end
            if not open_pot(a,target) then return false,"cookpot_busy" end
            stewer:StartCooking(a)
            if not stewer:IsCooking() then return false,"cookpot_cannot_cook" end
            q.meal_started=true;q.cook_seconds=30;return true
        elseif op=="harvest_meal" then
            local target,reason
        if E.place_target then target,reason=E.place_target(a,args.building_id) end
            if not target or target.prefab~="cookpot" then return false,reason or "cookpot_missing" end
            if E.distance(a,target)>4 then return false,"cookpot_too_far" end
            local stewer=target.components and target.components.stewer
            if not stewer or not stewer:IsDone() then return false,"meal_not_ready" end
            local product=stewer.product
            if not product or product~=args.product then return false,"meal_product_mismatch" end
            local before=E.count(a,product)
            local inv=a.components.inventory
            if not has_space(inv) then
                local stacks=inv and before>0 and inv:FindItems(function(item)
                    local stack=item.components.stackable
                    return item.prefab==product and stack and stack.RoomLeft and stack:RoomLeft()>0
                end)
                if not stacks or not stacks[1] then return false,"inventory_full" end
            end
            if not stewer:Harvest(a) then return false,"meal_harvest_failed" end
            if E.count(a,product)<=before then return false,"meal_not_in_inventory" end
            q.harvested_product=product;return true
        elseif op=="dry_meat" then
            local target,reason
            if E.place_target then target,reason=E.place_target(a,args.building_id) end
            if not target or target.prefab~="meatrack" then return false,reason or "meatrack_missing" end
            if E.distance(a,target)>4 then return false,"meatrack_too_far" end
            local prefab=args.prefab
            if not identifier(prefab) or not DRYABLE_MEATS[prefab] then return false,"invalid_dryable_meat" end
            local found=a.components.inventory:FindItems(function(i)
                return i:IsValid() and i.prefab==prefab and (i.components.dryable~=nil or i:HasTag("dryable"))
            end)
            local item=found[1]
            if not item then return false,"dryable_meat_not_carried" end
            local dryer=target.components and target.components.dryer
            if dryer then
                if dryer:IsDrying() or dryer:IsDone() then return false,"meatrack_not_empty" end
                local action=G.BufferedAction(a,target,G.ACTIONS.DRY,item)
                action.distance=3.5
                action:AddSuccessAction(function() q.dry_started=true end)
                return push(a,q,action)
            end
            local rack=target.components and target.components.dryingrack
            local c=target.components and target.components.container
            if not rack or not c then return false,"meatrack_unavailable" end
            local slot
            for i=1,(c.numslots or 3) do
                if not (c.slots or {})[i] and c:CanTakeItemInSlot(item,i) then slot=i;break end
            end
            if not slot then return false,"meatrack_not_empty" end
            local single=a.components.inventory:RemoveItem(item,false)
            if not single then return false,"dryable_meat_split_failed" end
            if not c:GiveItem(single,slot) then a.components.inventory:GiveItem(single);return false,"meatrack_insert_failed" end
            q.dry_started=true;return true
        elseif op=="harvest_rack" then
            local target,reason
            if E.place_target then target,reason=E.place_target(a,args.building_id) end
            if not target or target.prefab~="meatrack" then return false,reason or "meatrack_missing" end
            if E.distance(a,target)>4 then return false,"meatrack_too_far" end
            local dryer=target.components and target.components.dryer
            if dryer then
                if not dryer:IsDone() then return false,"rack_not_ready" end
                local product=dryer.product
                if not dryer:Harvest(a) then return false,"rack_harvest_failed" end
                q.rack_harvested=product;return true
            end
            local rack=target.components and target.components.dryingrack
            local c=target.components and target.components.container
            if not rack or not c then return false,"meatrack_unavailable" end
            for i=1,(c.numslots or 3) do
                local it=(c.slots or {})[i]
                if it and it:IsValid() and tostring(it.prefab):find("_dried",1,true) then
                    local taken=c:RemoveItemBySlot(i)
                    if taken then
                        local product=taken.prefab
                        a.components.inventory:GiveItem(taken)
                        q.rack_harvested=product;return true
                    end
                end
            end
            return false,"rack_not_ready"
        elseif op=="deploy" then
            local prefab=args.prefab
            if not identifier(prefab) or not DEPLOYABLES[prefab] then return false,"invalid_deployable" end
            local found=a.components.inventory:FindItems(function(i)
                return i:IsValid() and i.prefab==prefab and i.components.deployable~=nil
            end)
            local item=found[1]
            if not item then return false,"deployable_not_carried" end
            local ax,az=position(a)
            local cx=finite(args.x) and args.x or ax
            local cz=finite(args.z) and args.z or az
            local radius=finite(args.radius) and math.max(2,math.min(12,args.radius)) or 6
            local pt
            local planned
            if not args.nursery then
                -- The generic deploy action defaults to home with no radius.
                -- Use the full garden in that case, but honor an explicit radius.
                planned=Nursery.camp_sites(G,E,a,prefab,cx,cz,args.radius and radius or 12)
            end
            if planned then
                for _,p in ipairs(planned) do
                    local cand=G.Vector3(p.x,0,p.z)
                    if Nursery.reachable(G,E,a,p.x,p.z) and item.components.deployable:CanDeploy(cand) then
                        pt=cand;break
                    end
                end
            else
                for _,rad in ipairs({0,2.5,4,6,8,10}) do
                    if rad<=radius then
                        local steps=rad==0 and 1 or 8
                        for n=0,steps-1 do
                            local x,z=cx+math.cos(n*2*math.pi/steps)*rad,cz+math.sin(n*2*math.pi/steps)*rad
                            local cand=G.Vector3(x,0,z)
                            if E.valid_point(a,x,z,18) and item.components.deployable:CanDeploy(cand) then
                                pt=cand;break
                            end
                        end
                        if pt then break end
                    end
                end
            end
            if not pt then return false,"no_deploy_site" end
            if args.nursery and not Nursery.valid_site(G,E,a,prefab,pt.x,pt.z) then return false,"unsafe_planting_site" end
            q.deploy_prefab=prefab;q.before=E.count(a,prefab)
            local action=G.BufferedAction(a,nil,G.ACTIONS.DEPLOY,item,pt)
            action:AddSuccessAction(function() q.deployed=true end)
            return push(a,q,action)
        elseif op=="fertilize" then
            local target=valid_guid(args.target_guid) and G.Ents[args.target_guid]
            if not target or not target:IsValid() or target:HasTag("INLIMBO") or target:HasTag("burnt") or E.distance(a,target)>15 then
                return false,"fertilize_target_unavailable"
            end
            if not (target.components and target.components.pickable and target.components.pickable.IsBarren and target.components.pickable:IsBarren()) then
                return false,"plant_not_barren"
            end
            local prefab=args.fertilizer_prefab
            if args.nursery then
                local x,z=position(target)
                if not target.components.pickable.transplanted or not Nursery.reachable(G,E,a,x,z) then
                    return false,"plant_out_of_reach"
                end
            end
            if not identifier(prefab) or not FERTILIZERS[prefab] then return false,"invalid_fertilizer" end
            local found=a.components.inventory:FindItems(function(i)
                return i:IsValid() and i.prefab==prefab and i.components.fertilizer~=nil
            end)
            local item=found[1]
            if not item then return false,"fertilizer_not_carried" end
            q.fert_target=target;q.fert_prefab=prefab;q.before=E.count(a,prefab)
            local action=G.BufferedAction(a,target,G.ACTIONS.FERTILIZE,item)
            local receipt=Nursery.receipt(E,a,target,"fertilized")
            action:AddSuccessAction(function()
                q.fertilized=true
                if receipt then receipt.confirm() end
            end)
            return push(a,q,action)
        elseif op=="attack" then
            local target=valid_guid(args.target_guid) and G.Ents[args.target_guid]
            if not combat_target_valid(a,target,20) then return false,"enemy_unavailable" end
            local min_hp=tonumber(args.min_health_ratio) or 0.35
            if min_hp<0.15 then min_hp=0.15 elseif min_hp>0.85 then min_hp=0.85 end
            local hp_ratio=a.components.health and a.components.health.GetPercent and a.components.health:GetPercent() or 1
            if hp_ratio<min_hp then return false,"low_health_retreat" end
            if target.prefab=="tallbird" and E.single_bird then
                local ok,why=E.single_bird(a,target,E.now())
                if not ok then return false,why or "unsafe_single_bird" end
            end
            if target.prefab=="beefalo" and not bell.can_attack(a,target) then
                return false,"beefalo_not_isolated_or_protected"
            end
            q.attack_target=target
            -- Record hits on this target only. Damage alone cannot identify the attacker.
            if target.ListenForEvent and target.RemoveEventCallback then
                q.sister_hits=0
                q.actor_hits=0
                local function attacked(_,hit)
                    if not hit or (hit.damageresolved or hit.damage or 0)<=0 then return end
                    local bond=a.components.ghostlybond
                    if hit.attacker==a then
                        q.actor_hits=q.actor_hits+1
                        if target.prefab=="beefalo" then q.swings_since_dodge=(q.swings_since_dodge or 0)+1 end
                    elseif bond and bond.summoned and bond.ghost and hit.attacker==bond.ghost then
                        q.sister_hits=q.sister_hits+1
                    end
                end
                local function died() q.target_died=true end
                target:ListenForEvent("attacked",attacked)
                target:ListenForEvent("death",died)
                q.close_combat=function()
                    if target:IsValid() then
                        target:RemoveEventCallback("attacked",attacked)
                        target:RemoveEventCallback("death",died)
                    end
                end
            end
            q.target_prefab=target.prefab
            if target.prefab=="spiderden" then
                q.den_max=target.components.health and target.components.health.maxhealth
            end
            q.target_hp_before=target.components.health and target.components.health.currenthealth or 0
            local max_hp=target.components.health and target.components.health.maxhealth or 0
            q.kite_hits=KITE_HITS[target.prefab] or ((not NO_KITE[target.prefab] and max_hp>=250) and 2 or nil)
            q.kite_state="engage"
            q.swings_since_dodge=0
            q.dodge_until=0
            q.min_health_ratio=min_hp
            q.combat_deadline=E.now()+(q.kite_hits and 20 or 12)
            if target.prefab=="tallbird" and E.single_bird then
                q.combat_deadline=E.now()+65
                return true
            end
            q.last_swing=E.now()
            a.components.combat:SetTarget(target)
            return push(a,q,strike(a,target))
        elseif op=="ignite_tree" then
            local target=valid_guid(args.tree_guid) and G.Ents[args.tree_guid]
            if not target or not target:IsValid() or not IGNITE_TREES[target.prefab] or target:HasTag("burnt") or target:HasTag("stump") or target:HasTag("monster") or target:HasTag("plantcreature") then
                return false,"tree_unavailable"
            end
            if E.distance(a,target)>15 then return false,"tree_too_far" end
            -- Recheck after equipping the torch. Someone may have moved
            -- into the spread radius since the controller observed the tree.
            local fresh=A.camp_work(a,{target}).trees[1]
            if not fresh or fresh.status~="ignitable" then return false,"tree_not_isolated" end
            local torch=a.components.inventory:GetEquippedItem(G.EQUIPSLOTS.HANDS)
            if not torch or torch.prefab~="torch" or not healthy(torch) then return false,"equipped_torch_required" end
            if not q.ignite_target then
                q.ignite_target=target
                wake_ignite_tree(target)
            end
            if not (target.components and target.components.burnable) then
                q.ignite_wake_until=q.ignite_wake_until or (E.now()+1)
                return true
            end
            q.ignite_wake_until=nil
            return push(a,q,G.BufferedAction(a,target,G.ACTIONS.LIGHT,torch))
        elseif op=="equip" then
            local item=valid_guid(args.item_guid) and carried(a,args.item_guid)
            if not item or not can_equip(a,item) then return false,"item_not_equippable" end
            q.item_guid=item.GUID
            -- The darkness reflex may already have equipped this exact torch.
            -- At night use the same synchronous inventory operation so no
            -- buffered EQUIP can race the reflex between check and commit.
            if item.prefab=="torch" then
                local inv=a.components.inventory
                if inv:IsItemEquipped(item) then return true end
                if G.TheWorld and G.TheWorld.state and G.TheWorld.state.isnight then
                    inv:Equip(item)
                    if not inv:IsItemEquipped(item) then return false,"item_not_equippable" end
                    return true
                end
            end
            q.combat_gear=(item.components.armor~=nil) or (item.components.weapon~=nil and item.components.tool==nil)
            return push(a,q,G.BufferedAction(a,nil,G.ACTIONS.EQUIP,item))
        elseif op=="unequip" then
            local item=valid_guid(args.item_guid) and carried(a,args.item_guid)
            local accepted,reason=Storage.stow(a,item)
            if not accepted then return false,reason end
            q.stowed=true;return true
        elseif op=="work" then
            local row=valid_guid(args.target_guid) and A.work_target(a,args.target_guid)
            if not row or row.work~=args.work then return false,"work_target_unavailable" end
            if row.work=="HAMMER" and (not r or not managed_host(a,r) or args.salvage_house~=true) then
                return false,"house_not_selected"
            end
            if args.nursery and row.work=="DIG" then
                local home=a._jev_companion_places and a._jev_companion_places.home
                if not row.wild_ready or not home or (row.x-home.x)^2+(row.z-home.z)^2<=144
                    or G.TheWorld.state.isnight or not Nursery.reachable(G,E,a,row.x,row.z) then
                    return false,"unsafe_nursery_dig"
                end
            end
            local tool=a.components.inventory:GetEquippedItem(G.EQUIPSLOTS.HANDS)
            if not tool or not healthy(tool) or not supports_work(tool,row.work) then return false,"equipped_tool_required" end
            q.work_target=G.Ents[row.guid];q.work_before=row.remaining
            q.work_component=q.work_target.components.workable
            if row.prefab=="rock_ice" then q.ice_stage=q.work_target.stage end
            local act=G.BufferedAction(a,q.work_target,G.ACTIONS[row.work],tool)
            if args.continuous==true and (row.work=="CHOP" or row.work=="MINE")
                and r and (r.portal_auto or managed_host(a,r)) and (tonumber(E.action_delay_ms) or 0)==0 then
                Continuous.work(G,E,a,q,r,tool,act)
                a.components.locomotor:PushAction(act,true)
                return true
            end
            return push(a,q,act)
        elseif op=="craft" or op=="place" then
            local builder=a.components.builder
            if builder and builder.EvaluateTechTrees then builder:EvaluateTechTrees() end
            local row,recipe=A.recipe(a,args.recipe_id)
            if not row or not row.ready or row.placement~=(op=="place") then return false,row and row.reason or "unknown_recipe" end
            local point
            if op=="place" and row.product=="campfire" and (r.portal_auto or managed_host(a,r)) and a._jev_cooking_fire then
                local last=G.Ents[a._jev_cooking_fire]
                local fuel=last and last:IsValid() and last.components.fueled
                if fuel and not fuel:IsEmpty() and E.distance(a,last)<=12 then
                    return false,"field_fire_already_placed"
                end
            end
            if op=="place" then point=site(a,recipe,args);if not point then return false,"no_safe_placement_site" end end
            q.product=row.product;q.before=E.count(a,row.product);q.site=point;q.preexisting={}
            local pre_hand=a.components.inventory and a.components.inventory:GetEquippedItem(G.EQUIPSLOTS.HANDS)
            q.pre_hand_guid=pre_hand and pre_hand.GUID or nil
            if point then for _,e in ipairs(G.TheSim:FindEntities(point.x,0,point.z,2)) do q.preexisting[e.GUID]=true end end
            local knows=builder:KnowsRecipe(recipe,true)
            local canproto=prototype(builder,recipe,builder.accessible_tech_trees_no_temp)
            local usingtemp=not knows and not canproto
            -- Only the builder's event identifies its own chest. The nearby
            -- placement scan in progress() is never evidence of ownership.
            local slot=a._jev_companion_slot
            if point and ((row.product=="treasurechest" and farm.can_mark_bin(a)) or Storage.is_granary(row.product)) then
                if not a._jev_bin_listener then
                    a._jev_bin_listener=true
                    a:ListenForEvent("buildstructure",function(actor,data)
                        local pending=actor._jev_pending_bin
                        local item=data and data.item
                        if actor==a and pending and item and item.prefab==pending.request.product
                            and (pending.starting or pending.record.active==pending.request)
                            and pending.slot==actor._jev_companion_slot and not pending.request.preexisting[item.GUID] then
                            actor._jev_pending_bin=nil
                            if Storage.is_granary(item.prefab) then Storage.mark_granary(actor,item)
                            else farm.mark_bin(actor,item,true) end
                        end
                    end)
                end
                a._jev_pending_bin={slot=slot,request=q,record=r,starting=true}
            end
            local accepted=builder:MakeRecipe(recipe,point,0,nil,function()
                q.native_succeeded=true
                if usingtemp then builder:ConsumeTempTechBonuses() end
                if not knows and canproto and builder:CanLearn(recipe.name) then
                    builder:ActivateCurrentResearchMachine(recipe);builder:UnlockRecipe(recipe.name)
                elseif not recipe.nounlock then builder:AddRecipe(recipe.name) end
            end)
            if a._jev_pending_bin and a._jev_pending_bin.request==q then
                if accepted then a._jev_pending_bin.starting=false else a._jev_pending_bin=nil end
            end
            if not accepted then return false,"builder_rejected" end
            watch(a,args.recipe_id)
            local action=a.GetBufferedAction and a:GetBufferedAction()
            if action and action.recipe==args.recipe_id and action.AddFailAction then action:AddFailAction(function() q.native_failure="build_failed" end) end
            return true
        end
        return false,"unsupported_action"
    end
    function A.progress(a,q,r)
        if q.deferred then
            local accepted,reason=A.start(a,q,r)
            if not accepted then return "failed",reason end
            return
        end
        if q.op=="farm_plot" and q.job then return farm.progress(a,q.job) end
        if q.op=="abigail_command" then return sister.progress(q) end
        if q.op=="beefalo_bell" then return bell.progress(q) end
        if q.op=="pond_fish" then return fishing.progress(a,q) end
        if q.op=="eat" and q.roasting and q.cooked then
            q.roasting=nil
            q.native_succeeded=nil
            q.deferred=true
            return
        end
        if q.op=="eat" and q.eat_complete then
            return "completed","food_eaten",{task_key=q.args.task_key,count=q.receipt.count,eaten_prefab=q.eaten_prefab}
        elseif q.op=="heal" and q.heal_complete then
            return "completed","healed",{task_key=q.args.task_key,count=q.receipt.count}
        elseif q.op=="refuel" and q.refuel_complete then
            return "completed","fuel_added",{task_key=q.args.task_key,count=q.receipt.count,building_id=q.args.building_id}
        elseif q.op=="set_home" and q.home_id then
            return "completed","home_set",{home_id=q.home_id,anchor_id=q.args.anchor_id}
        elseif q.op=="cook_load" and q.cook_loaded then
            return "completed","one_item_transferred",{building_id=q.args.building_id,prefab=q.args.prefab}
        elseif q.op=="start_meal" and q.meal_started then
            return "completed","pot_started",{building_id=q.args.building_id,cook_seconds=q.cook_seconds}
        elseif q.op=="harvest_meal" and q.harvested_product then
            return "completed","meal_harvested:"..tostring(q.harvested_product),{building_id=q.args.building_id,product=q.harvested_product}
        elseif q.op=="dry_meat" then
            if q.dry_started then return "completed","meat_drying",{building_id=q.args.building_id,prefab=q.args.prefab} end
        elseif q.op=="harvest_rack" and q.rack_harvested then
            return "completed","rack_harvested:"..tostring(q.rack_harvested),{building_id=q.args.building_id,product=q.rack_harvested}
        elseif q.op=="deploy" then
            if q.deployed or (q.deploy_prefab and E.count(a,q.deploy_prefab)<(q.before or 0)) then
                return "completed","deployed",{prefab=q.deploy_prefab}
            end
        elseif q.op=="fertilize" then
            local t=q.fert_target
            local ok_barren=t and t:IsValid() and t.components and t.components.pickable and t.components.pickable.IsBarren and not t.components.pickable:IsBarren()
            if q.fertilized or ok_barren or (q.fert_prefab and E.count(a,q.fert_prefab)<(q.before or 0)) then
                return "completed","fertilized",{target_guid=q.args.target_guid,fertilizer_prefab=q.fert_prefab}
            end
        elseif q.op=="attack" then
            local target=q.attack_target
            local gone=not target or not target:IsValid()
            local dead=q.target_died or (not gone and target.components.health and target.components.health:IsDead())
            if gone and not dead then return "interrupted","enemy_unavailable" end
            if dead then
                if a.components.combat and a.components.combat.target==target then a.components.combat:SetTarget(nil) end
                return "completed","target_killed",{target_guid=q.args.target_guid,target_prefab=q.target_prefab}
            end
            -- The same den GUID can survive a queen spawning. The old engagement is stale.
            if q.den_max and target.components.health and target.components.health.maxhealth~=q.den_max then
                if a.components.combat and a.components.combat.target==target then a.components.combat:SetTarget(nil) end
                a:ClearBufferedAction()
                return "interrupted","spiderden_stage_changed",{target_guid=target.GUID,target_prefab="spiderden"}
            end
            if target.prefab=="beefalo" and not bell.can_attack(a,target) then
                if a.components.combat.target==target then a.components.combat:SetTarget(nil) end
                a:ClearBufferedAction()
                return "interrupted","beefalo_not_isolated_or_protected"
            end
            if E.passive_shadow and E.passive_shadow(a,target) then
                if a.components.combat and a.components.combat.target==target then a.components.combat:SetTarget(nil) end
                return "interrupted","enemy_unavailable"
            end
            local hp_ratio=a.components.health and a.components.health.GetPercent and a.components.health:GetPercent() or 1
            if hp_ratio<(q.min_health_ratio or 0.35) then
                if a.components.combat and a.components.combat.target==target then a.components.combat:SetTarget(nil) end
                return "interrupted","low_health_retreat",{target_guid=q.args.target_guid,health_ratio=math.floor(hp_ratio*100+0.5)/100}
            end
            if E.distance(a,target)>22 then
                if a.components.combat and a.components.combat.target==target then a.components.combat:SetTarget(nil) end
                return "failed","target_escaped",{target_guid=q.args.target_guid}
            end
            local now=E.now()
            if now>=(q.combat_deadline or 0) then
                if a.components.combat and a.components.combat.target==target then a.components.combat:SetTarget(nil) end
                local hp_now=target.components.health and target.components.health.currenthealth or 0
                if hp_now<(q.target_hp_before or 0) then
                    return "completed","combat_progressed",{target_guid=q.args.target_guid,target_prefab=q.target_prefab,remaining_hp=math.floor(hp_now+0.5)}
                end
                return "failed","combat_timeout",{target_guid=q.args.target_guid}
            end
            if target.prefab=="tallbird" and E.single_bird then
                local ok,why=E.single_bird(a,target,now)
                if not ok then return "interrupted",why or "unsafe_single_bird" end
                return
            end
            local busy=a.sg and a.sg.HasStateTag and (a.sg:HasStateTag("attack") or a.sg:HasStateTag("busy"))
            -- Team aggro coop: only kite when this actor holds aggro; free-DPS when enemy targets a teammate.
            local enemy_target=target.components.combat and target.components.combat.target
            local should_kite=q.kite_hits~=nil and (enemy_target==nil or enemy_target==a)
            local dist=E.distance(a,target)
            local enemy_attacking=target.sg and target.sg.HasStateTag and target.sg:HasStateTag("attack")
            local bull=target.prefab=="beefalo"
            local combat=target.components.combat
            local cooldown=bull and combat and combat.GetCooldown and combat:GetCooldown()
            -- Dodge an incoming swing first. During the bull's recovery do
            -- not spend the whole opening running from a queued (missed) hit.
            local ready_to_dodge=(q.swings_since_dodge or 0)>=(q.kite_hits or math.huge)
            if bull and cooldown then
                ready_to_dodge=(q.swings_since_dodge or 0)>0 and cooldown<=.55
            end
            if q.kite_state=="dodge" then
                if (now>=(q.dodge_until or 0) and not (bull and enemy_attacking))
                    or (not enemy_attacking and dist>=4.5) or not should_kite then
                    if E.trace and q.dodge_started then
                        local hit=a._jev_last_hit
                        E.trace("buddy_dodge_end",{buddy_guid=a.GUID,target_guid=target.GUID,
                            distance=dist,hit_during_step=hit and hit.time>=q.dodge_started and hit.attacker_guid==target.GUID or false})
                    end
                    q.kite_state="engage"
                    q.swings_since_dodge=0
                else
                    return
                end
            elseif should_kite and not busy and dist<=4.2 and (enemy_attacking or ready_to_dodge) then
                local ax,az=position(a);local tx,tz=position(target)
                local dx,dz=ax-tx,az-tz;local norm=math.sqrt(dx*dx+dz*dz)
                if norm<0.01 then dx,dz,norm=1,0,1 end
                local ux,uz=dx/norm,dz/norm
                local dodge_x,dodge_z
                for _,ang in ipairs({0,0.78,-0.78,1.57,-1.57}) do
                    local c,s=math.cos(ang),math.sin(ang)
                    local cx=ax+(ux*c-uz*s)*4.5
                    local cz=az+(ux*s+uz*c)*4.5
                    if E.valid_point(a,cx,cz,8) then dodge_x,dodge_z=cx,cz;break end
                end
                if dodge_x then
                    q.kite_state="dodge"
                    q.dodge_started=now
                    q.dodge_until=now+0.75
                    q.swings_since_dodge=0
                    a:ClearBufferedAction()
                    E.move(a,dodge_x,dodge_z)
                    return
                end
            end
            if not busy and (not a.components.combat:InCooldown()) and now-(q.last_swing or 0)>=0.35 then
                q.last_swing=now
                if not bull then q.swings_since_dodge=(q.swings_since_dodge or 0)+1 end
                a.components.combat:SetTarget(target)
                a.components.locomotor:PushAction(strike(a,target),true)
            end
            return
        elseif q.op=="ignite_tree" then
            local target=q.ignite_target
            local burn=target and target:IsValid() and target.components and target.components.burnable or nil
            if q.ignite_wake_until then
                if not target:IsValid() or G.Ents[q.args.tree_guid]~=target then return "failed","tree_unavailable" end
                if not burn then
                    if E.now()>=q.ignite_wake_until then return "failed","tree_not_burnable" end
                    return
                end
                -- Recheck isolation, reach and the equipped torch after the wake tick.
                local accepted,reason=A.start(a,q,r)
                if not accepted then return "failed",reason end
                return
            end
            local lit=target and target:IsValid() and (target:HasTag("burnt") or target:HasTag("fire")
                or (burn and burn:IsBurning()))
            if lit and not q.site_seen then
                local tx,tz=position(target)
                CampMemory.lit(a,q.args.tree_guid,tx,tz,E.now())
                q.site_seen=true
            end
            -- Smoldering warrants retreat, but cannot confirm a charcoal fire.
            local smoldering=burn and burn.IsSmoldering and burn:IsSmoldering()
            local self_burning=a.components and a.components.burnable and a.components.burnable:IsBurning()
            if not lit and not smoldering and not self_burning and q.native_succeeded then
                q.ignite_grace_until=q.ignite_grace_until or (E.now()+0.6)
                if E.now()>=q.ignite_grace_until then
                    return "failed","tree_did_not_ignite"
                end
                return
            end
            if lit or smoldering or self_burning then
                -- Heat persists ten units from the flame, beyond direct fire damage.
                local function cool(x,z,radius)
                    for _,e in ipairs(G.TheSim:FindEntities(x,0,z,radius,nil,{"INLIMBO","FX","DECOR"})) do
                        if e~=a and e:IsValid() and (e:HasTag("fire") or ((e.components or {}).burnable and e.components.burnable:IsBurning())) then
                            return false
                        end
                    end
                    return true
                end
                local ax,az=position(a)
                local far=(not target or not target:IsValid() or E.distance(a,target)>=10.5) and cool(ax,az,10)
                if not far and (not q.retreat_started or (q.retreat_dest and not cool(q.retreat_dest.x,q.retreat_dest.z,10))) then
                    q.retreat_started=true
                    q.retreat_deadline=q.retreat_deadline or E.now()+4
                    local tx,tz=ax,az
                    if target and target:IsValid() then tx,tz=position(target) end
                    local base=math.atan2(az-tz,ax-tx)
                    local dest
                    for _,dist in ipairs({12,13,11,14}) do
                        for _,off in ipairs({0,math.pi/6,-math.pi/6,math.pi/3,-math.pi/3,math.pi/2,-math.pi/2}) do
                            local rx,rz=tx+math.cos(base+off)*dist,tz+math.sin(base+off)*dist
                            if E.valid_point(a,rx,rz,14) and cool(rx,rz,10.5) then
                                local safe=true
                                for i=1,5 do
                                    local x,z=ax+(rx-ax)*i/6,az+(rz-az)*i/6
                                    if not E.valid_point(a,x,z,14) or not cool(x,z,1.5) then
                                        safe=false;break
                                    end
                                end
                                if safe then dest={x=rx,z=rz};break end
                            end
                        end
                        if dest then break end
                    end
                    q.retreat_dest=dest
                end
                if far or not q.retreat_dest or E.now()>=(q.retreat_deadline or 0) then
                    E.stop(a)
                    if not far then return "failed","retreat_failed" end
                    if lit then return "completed","tree_ignited",{tree_guid=q.args.tree_guid} end
                    return "failed","tree_did_not_ignite"
                end
                if q.retreat_dest and (not a.sg or not a.sg.HasStateTag or not a.sg:HasStateTag("busy")) then
                    E.move(a,q.retreat_dest.x,q.retreat_dest.z)
                end
                return
            end
        elseif q.op=="equip" then
            local item=carried(a,q.item_guid)
            if item and a.components.inventory:IsItemEquipped(item) then return "completed","equipped" end
        elseif q.op=="unequip" and q.stowed then return "completed","unequipped"
        elseif q.op=="work" then
            if q.repeat_pending then return end
            local e=q.work_target
            -- The final chop replaces CHOP workable with a fresh DIG workable on the stump.
            -- Compare the original component; the new stump's counter is unrelated.
            local w=q.work_component
            -- Each mined ice layer drops loot and resets the *same* workable.
            if q.native_succeeded and q.ice_stage and e and e:IsValid() then
                local size={tall=3,medium=2,short=1,empty=0}
                if size[e.stage] and size[q.ice_stage] and size[e.stage]<size[q.ice_stage] then
                    return "completed",e.stage=="empty" and "work_finished" or "work_progressed"
                end
            end
            if w and w:GetWorkLeft()<q.work_before then
                return "completed",w:GetWorkLeft()<=0 and "work_finished" or "work_progressed"
            end
            if q.native_succeeded then
                if not e or not e:IsValid() or not e.components.workable or e.components.workable:GetWorkLeft()<=0 then return "completed","work_finished" end
                return "failed","work_did_not_progress"
            end
        elseif q.op=="craft" then
            if E.count(a,q.product)>q.before then
                if q.product=="torch" or q.product=="lantern" or q.product=="lighter" then
                    local state=G.TheWorld and G.TheWorld.state or {}
                    local lw=a.LightWatcher
                    local in_dark=(state.isnight==true and state.isfullmoon~=true) or (lw and lw.IsInLight and lw:IsInLight()==false)
                    local inv=a.components and a.components.inventory
                    if not in_dark and inv then
                        local hand=inv:GetEquippedItem(G.EQUIPSLOTS.HANDS)
                        if hand and hand:IsValid() and hand.prefab==q.product and hand.GUID~=q.pre_hand_guid then
                            Storage.stow(a,hand)
                        end
                    end
                end
                return "completed","inventory_increased"
            end
        elseif q.op=="place" and q.native_succeeded then
            for _,e in ipairs(G.TheSim:FindEntities(q.site.x,0,q.site.z,2)) do
                if e:IsValid() and e.prefab==q.product and not q.preexisting[e.GUID] then
                    a._jev_companion_last_build=e.GUID
                    if e.prefab=="campfire" or e.prefab=="firepit" then a._jev_cooking_fire=e.GUID end
                    return "completed","new_structure_observed"
                end
            end
        end
        if q.native_failure then return "failed",q.native_failure end
    end
    function A.snapshot(a,entities)
        local works,structures,equipment,recipes={},{},{},{}
        local products={}
        if a.components.builder and G.GetValidRecipe then
            if a.components.builder.EvaluateTechTrees then a.components.builder:EvaluateTechTrees() end
            -- The snapshot is byte-limited and newest recipes are read first.
            -- Keep the real bed recipe visible, and request a garland only when affordable.
            -- Keep preservation options in the live budget, even before finding gears.
            for _,id in ipairs({"zx_granary_veggie","zx_granary_meat"}) do
                if G.GetValidRecipe(id) then watch(a,id) end
            end
            watch(a,"icebox")
            watch(a,"meatrack")
            watch(a,"tent")
            watch(a,"sewing_kit")
            if E.is_host_manager and E.is_host_manager(a) then
                watch(a,"beef_bell");watch(a,"beefalohat");watch(a,"hambat")
            end
            local inv=a.components.inventory
            if inv and inv.Has and inv:Has("petals",12) then watch(a,"flowerhat") end
            if inv and inv.Has and inv:Has("pigskin",1) then watch(a,"footballhat") end
            if a.prefab=="wickerbottom" then
                for _,id in ipairs({"birdtrap","birdcage","papyrus","book_horticulture","farm_plow_item","farm_hoe","wateringcan",
                    "cookpot","cutstone","shovel","rope","torch"}) do watch(a,id) end
            elseif a.prefab=="wathgrithr" then
                local st=G.TheWorld and G.TheWorld.state
                if st and (st.iswinter or (st.isautumn and (st.remainingdaysinseason or 99)<=5)) then
                    for _,id in ipairs({"razor","earmuffshat","winterhat","beefalohat","heatrock"}) do watch(a,id) end
                end
            end
            watch(a,"backpack")
            watch(a,"axe");local bytes=0
            for index=#a._jev_companion_recipes,1,-1 do
                local id=a._jev_companion_recipes[index]
                local row=A.recipe(a,id)
                if row then
                    local cost=E.encoded_size and E.encoded_size(row) or 0
                    if bytes+cost<=16000 then recipes[id]=row;bytes=bytes+cost end
                    if row.placement then products[row.product]=true end
                end
            end
        end
        for _,e in ipairs(entities) do
            local row=A.work_target(a,e.GUID);if row then works[#works+1]=row end
            local is_fire=FIRE_PREFABS[e.prefab] and e:IsValid() and not e:HasTag("INLIMBO") and not is_burnt(e) and E.distance(a,e)<=20
            if (is_fire or usable(a,e,20)) and (e:HasTag("structure") or products[e.prefab] or FIRE_PREFABS[e.prefab]) then
                local x,z=position(e);structures[#structures+1]={guid=e.GUID,prefab=e.prefab,x=x,z=z}
            end
        end
        table.sort(works,function(l,r) return l.distance<r.distance end)
        local selected,seen,rest={},{},{}
        for _,row in ipairs(works) do
            if not seen[row.prefab] then selected[#selected+1]=row;seen[row.prefab]=true else rest[#rest+1]=row end
        end
        local work_targets_complete=#works<=24
        for _,row in ipairs(rest) do if #selected>=24 then break end;selected[#selected+1]=row end
        while #selected>24 do table.remove(selected) end
        works=selected
        table.sort(structures,function(l,r)
            if l.guid==a._jev_companion_last_build then return true elseif r.guid==a._jev_companion_last_build then return false end
            return l.guid<r.guid
        end)
        while #structures>24 do table.remove(structures) end
        local gear=a.components.inventory:FindItems(function(i) return i.components.equippable~=nil end)
        table.sort(gear,function(l,r)
            local le,re=not not a.components.inventory:IsItemEquipped(l),not not a.components.inventory:IsItemEquipped(r)
            if le~=re then return le end;return l.GUID<r.GUID
        end)
        for _,item in ipairs(gear) do
            if #equipment>=24 then break end
            if item.components.equippable then
            local tools={}
            for _,name in ipairs(WORK_ACTIONS) do if supports_work(item,name) then tools[#tools+1]=name end end
            local equipped=not not a.components.inventory:IsItemEquipped(item)
            local can_unequip,unequip_reason
            if equipped then can_unequip,unequip_reason=Storage.can_stow(a,item) end
            local dmg=item.components.weapon and type(item.components.weapon.damage)=="number" and item.components.weapon.damage or 0
            local arm=item.components.armor and type(item.components.armor.absorb_percent)=="number" and item.components.armor.absorb_percent or 0
            local ins,ins_t
            if item.components.insulator and item.components.insulator.GetInsulation then
                ins,ins_t=item.components.insulator:GetInsulation()
            end
            ins=type(ins)=="number" and ins or 0
            local ins_type=ins>0 and ((G.SEASONS and ins_t==G.SEASONS.SUMMER or tostring(ins_t):lower()=="summer") and "summer" or "winter") or nil
            local wp=item.components.waterproofer and item.components.waterproofer.GetEffectiveness and item.components.waterproofer:GetEffectiveness() or 0
            wp=type(wp)=="number" and wp or 0
            equipment[#equipment+1]={guid=item.GUID,prefab=item.prefab,slot=item.components.equippable.equipslot,
                equipped=equipped,can_unequip=can_unequip,unequip_reason=unequip_reason,usable=healthy(item),
                burn_seconds=item.prefab=="torch" and burn_seconds(item.components.fueled) or nil,
                fuel_percent=item.prefab=="torch" and item.components.fueled and item.components.fueled:GetPercent() or nil,
                tools=tools,damage=dmg>0 and dmg or nil,armor=arm>0 and arm or nil,
                armor_percent=arm>0 and item.components.armor.GetPercent and item.components.armor:GetPercent() or nil,
                insulation=ins>0 and ins or nil,insulation_type=ins_type,waterproof=wp>0 and wp or nil}
            end
        end
        return {work_targets=works,work_targets_complete=work_targets_complete,structures=structures,equipment=equipment,recipes=recipes}
    end
    return A
end
return M

"""catalog_titles: page titles grouped into games (key, version, edition, group, build)."""
from __future__ import annotations

import pytest

from gamedock.catalog_titles import (
    game_key,
    label_of,
    parse_entry,
    parse_title,
    release_identity,
    slug_text,
    version_sort,
)

SOURCE = "https://repack-games.com/"
FIELDS = ("game", "key", "version", "edition", "group", "build")

# Real catalog pages from the 2026-11-10 snapshot of the owner's index (read-only copy).
# (url path, verified heading or None when only the slug is known,
#  (game, key, version, edition, group, build))
REAL_PAGES = [
    ('007-first-light-build-23531465-hypervisor-p2p-free-download/', '007 First Light Build 23531465 HYPERVISOR-P2P Free Online Steam Games for PC',
     ('007 First Light', '007firstlight', '', '', 'HYPERVISOR-P2P', '23531465')),
    ('10mg-stroke-v1-1-0-free-download/', '10mg Stroke v1.1.0 Free Online Steam Games for PC',
     ('10mg Stroke', '10mgstroke', '1.1.0', '', '', '')),
    ('007-first-light-deluxe-edition-v1-1-1-free-download/', '007 First Light Deluxe Edition Free Download (v1.1.1)',
     ('007 First Light', '007firstlight', '1.1.1', 'Deluxe Edition', '', '')),
    ('007-first-light-build-23685521-hypervisor-p2p-free-download/', '007 First Light Free Download (v1.3.2)',
     ('007 First Light', '007firstlight', '1.3.2', '', '', '')),
    ('%e4%be%a0%e5%ae%a2%e9%a3%8e%e4%ba%91%e4%bc%a0%e5%89%8d%e4%bc%a0tale-of-wuxiathe-pre-sequel-free-download-vi1/', '侠客风云传前传(Tale of Wuxia:The Pre-Sequel) Free Download (v20171108)',
     ('侠客风云传前传 Tale of Wuxia:The Pre-Sequel', '侠客风云传前传taleofwuxiathepresequel', '20171108', '', '', '')),
    ('%e5%96%b5%e5%8f%af%e8%8e%89%e7%9a%84%e5%85%94%e7%8e%a9%e5%81%b6-nyakoris-rabbit-doll-free-download-vi1/', '喵可莉的兔玩偶 – Nyakori’s Rabbit Doll Free Download',
     ("喵可莉的兔玩偶 - Nyakori's Rabbit Doll", '喵可莉的兔玩偶nyakorisrabbitdoll', '', '', '', '')),
    ('007-first-light-hypervisor-repack-free-download/', '007 First Light HYPERVISOR-Repack Free Online Steam Games for PC',
     ('007 First Light', '007firstlight', '', '', 'HYPERVISOR-Repack', '')),
    ('satisfactory-free-download-vi12/', 'Satisfactory Free Download (v1.2.4.1)',
     ('Satisfactory', 'satisfactory', '1.2.4.1', '', '', '')),
    ('10mg-sealed-estate-v1-01-free-download/', '10mg Sealed Estate v1.01 Free Online Steam Games for PC',
     ('10mg Sealed Estate', '10mgsealedestate', '1.01', '', '', '')),
    ('10s-forever-build-20774552-free-download-2/', '10S FOREVER Build 20774552 Free Online Steam Games for PC',
     ('10S FOREVER', '10sforever', '', '', '', '20774552')),
    ('%ce%b4v-rings-of-saturn-free-download-vi1-vi12/', 'ΔV: Rings of Saturn Free Download (v1.50.4 & ALL DLC)',
     ('ΔV: Rings of Saturn', 'δvringsofsaturn', '1.50.4', '', '', '')),
    ('satisfactory-free-download/', 'Satisfactory Free Download (v1.2.3.1hf + Co-op)',
     ('Satisfactory', 'satisfactory', '1.2.3.1hf', '', '', '')),
    ('10s-forever-build-20774552-free-download-3/', '10S FOREVER Build 20774552 Free Online Steam Games for PC',
     ('10S FOREVER', '10sforever', '', '', '', '20774552')),
    ('007-first-light-hypervisor-p2p-free-download/', '007 First Light HYPERVISOR-P2P Free Online Steam Games for PC',
     ('007 First Light', '007firstlight', '', '', 'HYPERVISOR-P2P', '')),
    ('007-first-light-free-download/', '007 First Light PC game via Direct Download Links & Torrent Files, DLCs and instantly Get pre-install Steam',
     ('007 First Light', '007firstlight', '', '', '', '')),
    ('007-first-light-v1-0-1-hypervisor-p2p-free-download/', '007 First Light v1.0.1 HYPERVISOR-P2P Free Online Steam Games for PC',
     ('007 First Light', '007firstlight', '1.0.1', '', 'HYPERVISOR-P2P', '')),
    ('027-tenoke-free-download/', '027-TENOKE Free Online Steam Games for PC',
     ('027', '027', '', '', 'TENOKE', '')),
    ('007-first-light-free-download-v1-1-0/', '007 First Light PC game via Direct Download Links & Torrent Files, DLCs and instantly Get pre-install Steam',
     ('007 First Light', '007firstlight', '1.1.0', '', '', '')),
    ('books-of-grandura-build-15011929-free-download/', None,
     ('Books Of Grandura', 'booksofgrandura', '', '', '', '15011929')),
    ('coral-island-build-16541577-free-download/', None,
     ('Coral Island', 'coralisland', '', '', '', '16541577')),
    ('sulfur-build-18624447-free-download/', None,
     ('Sulfur', 'sulfur', '', '', '', '18624447')),
    ('soulstone-survivors-build-21223726-free-download/', None,
     ('Soulstone Survivors', 'soulstonesurvivors', '', '', '', '21223726')),
    ('dungeon-clawler-build-16642152-free-download/', None,
     ('Dungeon Clawler', 'dungeonclawler', '', '', '', '16642152')),
    ('roots-of-pacha-build-15921081-free-download/', None,
     ('Roots Of Pacha', 'rootsofpacha', '', '', '', '15921081')),
    ('night-gate-v1-0-4-p2p-free-download/', None,
     ('Night Gate', 'nightgate', '1.0.4', '', 'P2P', '')),
    ('car-for-sale-simulator-2023-v0-3-0-3-0xdeadc0de-free-download/', None,
     ('Car For Sale Simulator 2023', 'carforsalesimulator2023', '0.3.0.3', '', '0xdeadc0de', '')),
    ('dawn-of-man-v1-8-2-free-download/', None,
     ('Dawn Of Man', 'dawnofman', '1.8.2', '', '', '')),
    ('sea-of-thieves-v2-126-3805-2-p2p-free-download/', None,
     ('Sea Of Thieves', 'seaofthieves', '2.126.3805.2', '', 'P2P', '')),
    ('inari-v1-5-10-free-download/', None,
     ('Inari', 'inari', '1.5.10', '', '', '')),
    ('the-guild-gold-edition-v2-0-0-5-free-download/', None,
     ('The Guild', 'theguild', '2.0.0.5', 'Gold Edition', '', '')),
    ('bulwark-falconeer-chronicles-v20240405-p2p-free-download/', None,
     ('Bulwark Falconeer Chronicles', 'bulwarkfalconeerchronicles', '20240405', '', 'P2P', '')),
    ('ai-limit-deluxe-edition-v20250408-p2p-free-download/', None,
     ('Ai Limit', 'ailimit', '20250408', 'Deluxe Edition', 'P2P', '')),
    ('doll-impostor-v20250202-p2p-free-download/', None,
     ('Doll Impostor', 'dollimpostor', '20250202', '', 'P2P', '')),
    ('connection-the-nightmare-within-v20250209-p2p-free-download/', None,
     ('Connection The Nightmare Within', 'connectionthenightmarewithin', '20250209', '', 'P2P', '')),
    ('the-great-rebellion-v20240711-p2p-free-download/', None,
     ('The Great Rebellion', 'thegreatrebellion', '20240711', '', 'P2P', '')),
    ('nine-sols-v20251231-p2p-free-download/', None,
     ('Nine Sols', 'ninesols', '20251231', '', 'P2P', '')),
    ('the-operator-v2-3-tenoke-free-download-4/', None,
     ('The Operator', 'theoperator', '2.3', '', 'TENOKE', '')),
    ('jeepney-simulator-2-tenoke-free-download/', None,
     ('Jeepney Simulator 2', 'jeepneysimulator2', '', '', 'TENOKE', '')),
    ('kingdom-of-explorers-tenoke-free-download/', None,
     ('Kingdom Of Explorers', 'kingdomofexplorers', '', '', 'TENOKE', '')),
    ('terraformers-new-frontiers-tenoke-free-download/', None,
     ('Terraformers New Frontiers', 'terraformersnewfrontiers', '', '', 'TENOKE', '')),
    ('planternauts-tenoke-free-download/', None,
     ('Planternauts', 'planternauts', '', '', 'TENOKE', '')),
    ('kraken-city-tenoke-free-download/', None,
     ('Kraken City', 'krakencity', '', '', 'TENOKE', '')),
    ('grand-theft-auto-v-enhanced-v813-11-p2p-free-download-vi512/', None,
     ('Grand Theft Auto V', 'grandtheftautov', '813.11', 'Enhanced', 'P2P', '')),
    ('black-mesa-chapter-5-focal-point-p2p-free-download/', None,
     ('Black Mesa Chapter 5 Focal Point', 'blackmesachapter5focalpoint', '', '', 'P2P', '')),
    ('pathologic-3-v20260116-p2p-free-download/', None,
     ('Pathologic 3', 'pathologic3', '20260116', '', 'P2P', '')),
    ('cooking-simulator-v6-0-11-p2p-free-download-2-vi139/', None,
     ('Cooking Simulator', 'cookingsimulator', '6.0.11', '', 'P2P', '')),
    ('mechwarrior-5-clans-v1-0-114-p2p-free-download-2/', None,
     ('Mechwarrior 5 Clans', 'mechwarrior5clans', '1.0.114', '', 'P2P', '')),
    ('good-pizza-great-pizza-cooking-simulator-game-v5-15-2-p2p-free-download/', None,
     ('Good Pizza Great Pizza Cooking Simulator Game', 'goodpizzagreatpizzacookingsimulatorgame', '5.15.2', '', 'P2P', '')),
    ('fida-puti-samurai-v1-0b-repack-free-download/', None,
     ('Fida Puti Samurai', 'fidaputisamurai', '1.0b', '', 'Repack', '')),
    ('once-alive-repack-free-download/', None,
     ('Once Alive', 'oncealive', '', '', 'Repack', '')),
    ('contra-operation-galuga-build-13626439-repack-free-download-vi512/', None,
     ('Contra Operation Galuga', 'contraoperationgaluga', '', '', 'Repack', '13626439')),
    ('metal-gear-solid-2-sons-of-liberty-master-collection-version-v2-1-0-repack-free-download/', None,
     ('Metal Gear Solid 2 Sons Of Liberty Master Collection', 'metalgearsolid2sonsoflibertymastercollection', '2.1.0', '', 'Repack', '')),
    ('police-simulator-patrol-officers-ultimate-duty-edition-v22-2-2-repack-free-download/', None,
     ('Police Simulator Patrol Officers', 'policesimulatorpatrolofficers', '22.2.2', 'Ultimate Duty Edition', 'Repack', '')),
    ('mars-2120-v1-0-6-repack-free-download/', None,
     ('Mars 2120', 'mars2120', '1.0.6', '', 'Repack', '')),
    ('cyberpunk-2077-ultimate-edition-v2-12-gog-free-download-vvi44-vi512/', None,
     ('Cyberpunk 2077', 'cyberpunk2077', '2.12', 'Ultimate Edition', 'GOG', '')),
    ('farewell-north-gog-free-download/', None,
     ('Farewell North', 'farewellnorth', '', '', 'GOG', '')),
    ('king-of-the-monsters-2-the-next-thing-gog-free-download/', None,
     ('King Of The Monsters 2 The Next Thing', 'kingofthemonsters2thenextthing', '', '', 'GOG', '')),
    ('megaquarium-v4-1-0g-gog-free-download/', None,
     ('Megaquarium', 'megaquarium', '4.1.0g', '', 'GOG', '')),
    ('vampire-the-masquerade-bloodlines-2-premium-edition-v0-1-26-2-46897-10-gog-free-download/', None,
     ('Vampire The Masquerade Bloodlines 2', 'vampirethemasqueradebloodlines2', '0.1.26.2.46897.10', 'Premium Edition', 'GOG', '')),
    ('vessels-of-decay-gog-free-download/', None,
     ('Vessels Of Decay', 'vesselsofdecay', '', '', 'GOG', '')),
    ('way-of-the-hunter-v1-27-rune-free-download/', None,
     ('Way Of The Hunter', 'wayofthehunter', '1.27', '', 'RUNE', '')),
    ('senuas-saga-hellblade-ii-enhanced-rune-free-download/', None,
     ('Senuas Saga Hellblade II', 'senuassagahellbladeii', '', 'Enhanced', 'RUNE', '')),
    ('my-time-at-sandrock-love-chronicles-rune-free-download/', None,
     ('My Time At Sandrock Love Chronicles', 'mytimeatsandrocklovechronicles', '', '', 'RUNE', '')),
    ('risk-of-rain-2-hallowed-concepts-rune-free-download/', None,
     ('Risk Of Rain 2 Hallowed Concepts', 'riskofrain2hallowedconcepts', '', '', 'RUNE', '')),
    ('wartales-the-curse-of-rigel-rune-free-download/', None,
     ('Wartales The Curse Of Rigel', 'wartalesthecurseofrigel', '', '', 'RUNE', '')),
    ('grime-definitive-edition-rune-free-download/', None,
     ('Grime', 'grime', '', 'Definitive Edition', 'RUNE', '')),
    ('cuphead-the-delicious-last-course-v1-3-9-i_know-free-download/', None,
     ('Cuphead The Delicious Last Course', 'cupheadthedeliciouslastcourse', '1.3.9', '', 'I_KnoW', '')),
    ('fatal-fury-city-of-the-wolves-v1-5-0-101188-0xdeadcode-free-download/', None,
     ('Fatal Fury City Of The Wolves', 'fatalfurycityofthewolves', '1.5.0.101188', '', '0xdeadcode', '')),
    ('rest-area-simulator-build-25042026-0xdeadcode-free-download/', None,
     ('Rest Area Simulator', 'restareasimulator', '', '', '0xdeadcode', '25042026')),
    ('peak-v1-23-a-0xdeadcode-free-download/', None,
     ('Peak', 'peak', '1.23.a', '', '0xdeadcode', '')),
    ('the-book-of-outcasts-deluxe-pack-i_know-free-download/', None,
     ('The Book Of Outcasts Deluxe Pack', 'thebookofoutcastsdeluxepack', '', '', 'I_KnoW', '')),
    ('bodycam-build-12062024-0xdeadcode-free-download/', None,
     ('Bodycam', 'bodycam', '', '', '0xdeadcode', '12062024')),
    ('palworld-v0-3-12-63518-early-access-free-download/', None,
     ('Palworld', 'palworld', '0.3.12.63518', '', '', '')),
    ('the-severed-gods-early-access-free-download/', None,
     ('The Severed Gods', 'theseveredgods', '', '', '', '')),
    ('total-conflict-resistance-v0-95-3-early-access-free-download/', None,
     ('Total Conflict Resistance', 'totalconflictresistance', '0.95.3', '', '', '')),
    ('vampires-bloodlord-rising-v1-1-12-20084-early-access-free-download/', None,
     ('Vampires Bloodlord Rising', 'vampiresbloodlordrising', '1.1.12.20084', '', '', '')),
    ('chernobylite-2-exclusion-zone-v55921-early-access-free-download/', None,
     ('Chernobylite 2 Exclusion Zone', 'chernobylite2exclusionzone', '55921', '', '', '')),
    ('dimraeth-early-access-free-download/', None,
     ('Dimraeth', 'dimraeth', '', '', '', '')),
    ('lost-in-random-the-eternal-die-complete-edition-v85239-free-download/', None,
     ('Lost In Random The Eternal Die', 'lostinrandomtheeternaldie', '85239', 'Complete Edition', '', '')),
    ('dead-island-game-of-the-year-edition-free-download-v/', None,
     ('Dead Island', 'deadisland', '', 'Game Of The Year Edition', '', '')),
    ('need-for-speed-most-wanted-black-edition-v1-3-free-download/', None,
     ('Need For Speed Most Wanted', 'needforspeedmostwanted', '1.3', 'Black Edition', '', '')),
    ('this-land-is-my-land-founders-edition-v19014-p2p-free-download/', None,
     ('This Land Is My Land', 'thislandismyland', '19014', 'Founders Edition', 'P2P', '')),
    ('doom-3-bfg-edition-v20230124-free-download-vi512/', None,
     ('Doom 3', 'doom3', '20230124', 'Bfg Edition', '', '')),
    ('fallout-4-anniversary-edition-v1-11-159-0-p2p-free-download-vi512/', None,
     ('Fallout 4', 'fallout4', '1.11.159.0', 'Anniversary Edition', 'P2P', '')),
    ('voidbound-free-download-uncensored-v0-6d/', None,
     ('Voidbound', 'voidbound', '0.6d', 'Uncensored', '', '')),
    ('dawn-of-kagura-maikas-story-the-dragons-wrath-unrated-i_know-free-download/', None,
     ('Dawn Of Kagura Maikas Story The Dragons Wrath', 'dawnofkaguramaikasstorythedragonswrath', '', 'Unrated', 'I_KnoW', '')),
    ('nikoderiko-the-magical-world-directors-cut-repack-free-download/', None,
     ('Nikoderiko The Magical World', 'nikoderikothemagicalworld', '', 'Directors Cut', 'Repack', '')),
    ('the-witcher-enhanced-edition-directors-cut-v1-5-repack-free-download-vi319/', None,
     ('The Witcher', 'thewitcher', '1.5', 'Enhanced Edition Directors Cut', 'Repack', '')),
    ('death-stranding-directors-cut-v1-004-p2p-free-download-vi319/', None,
     ('Death Stranding', 'deathstranding', '1.004', 'Directors Cut', 'P2P', '')),
    ('ghost-of-tsushima-directors-cut-v1053-2-0528-1709-repack-free-download-vi512/', None,
     ('Ghost Of Tsushima', 'ghostoftsushima', '1053.2.0528.1709', 'Directors Cut', 'Repack', '')),
    ('mortal-kombat-11-free-download-vi1-v-vi512/', None,
     ('Mortal Kombat 11', 'mortalkombat11', '', '', '', '')),
    ('international-basketball-manager-23-free-download-vi12/', None,
     ('International Basketball Manager 23', 'internationalbasketballmanager23', '', '', '', '')),
    ('donut-county-free-download-vi1/', None,
     ('Donut County', 'donutcounty', '', '', '', '')),
    ('red-colony-uncensored-free-download-vi1/', None,
     ('Red Colony', 'redcolony', '', 'Uncensored', '', '')),
    ('kayak-vr-mirage-free-download-vi12/', None,
     ('Kayak Vr Mirage', 'kayakvrmirage', '', '', '', '')),
    ('gunsmith-simulator-free-download-vi501/', None,
     ('Gunsmith Simulator', 'gunsmithsimulator', '', '', '', '')),
    ('elin-build-20335648-free-download-2/', None,
     ('Elin', 'elin', '', '', '', '20335648')),
    ('caves-of-qud-build-16115705-free-download-2/', None,
     ('Caves Of Qud', 'cavesofqud', '', '', '', '16115705')),
    ('pier-solar-and-the-great-architects-v621728-free-download-2/', None,
     ('Pier Solar And The Great Architects', 'piersolarandthegreatarchitects', '621728', '', '', '')),
    ('electrician-simulator-v1-8-3-free-download-2/', None,
     ('Electrician Simulator', 'electriciansimulator', '1.8.3', '', '', '')),
    ('astronomics-build-21306384-free-download-2/', None,
     ('Astronomics', 'astronomics', '', '', '', '21306384')),
    ('elin-build-20607372-free-download-2/', None,
     ('Elin', 'elin', '', '', '', '20607372')),
    ('staffer-retro-a-supernatural-mystery-quest-free-download-v1-1-5/', None,
     ('Staffer Retro A Supernatural Mystery Quest', 'stafferretroasupernaturalmysteryquest', '1.1.5', '', '', '')),
    ('desktop-mate-widgets-calculator-free-download-v1-4-2/', None,
     ('Desktop Mate Widgets Calculator', 'desktopmatewidgetscalculator', '1.4.2', '', '', '')),
    ('teardown-free-download-v154/', None,
     ('Teardown', 'teardown', '154', '', '', '')),
    ('the-incident-at-galley-house-free-download-v20260918/', None,
     ('The Incident At Galley House', 'theincidentatgalleyhouse', '20260918', '', '', '')),
    ('vagrus-the-riven-realms-t-free-download-v1-4-00-0913/', None,
     ('Vagrus The Riven Realms T', 'vagrustherivenrealmst', '1.4.00.0913', '', '', '')),
    ('140-free-download-v10-10-2019-vi41/', None,
     ('140', '140', '10.10.2019', '', '', '')),
    ('warhammer-chaosbane-free-download-v/', None,
     ('Warhammer Chaosbane', 'warhammerchaosbane', '', '', '', '')),
    ('rolled-out-free-download-v/', None,
     ('Rolled Out', 'rolledout', '', '', '', '')),
    ('vr-rome-free-download-v/', None,
     ('Vr Rome', 'vrrome', '', '', '', '')),
    ('sekiro-shadows-die-twice-free-download-v/', None,
     ('Sekiro Shadows Die Twice', 'sekiroshadowsdietwice', '', '', '', '')),
    ('hunting-simulator-2-free-download-v/', None,
     ('Hunting Simulator 2', 'huntingsimulator2', '', '', '', '')),
    ('project-arrhythmia-free-download-v/', None,
     ('Project Arrhythmia', 'projectarrhythmia', '', '', '', '')),
    ('ninja-gaiden-master-collection-ninja-gaiden-%cf%832-free-download-vi1/', None,
     ('Ninja Gaiden Master Collection Ninja Gaiden Σ2', 'ninjagaidenmastercollectionninjagaidenσ2', '', '', '', '')),
    ('golf-club-wasteland-%e9%ab%98%e5%b0%94%e5%a4%ab%ef%bc%9a%e5%ba%9f%e5%9c%9f-free-download-vi12/', None,
     ('Golf Club Wasteland 高尔夫:废土', 'golfclubwasteland高尔夫废土', '', '', '', '')),
    ('akatori-%d1%81hapter-one-v1-0-8-free-download/', None,
     ('Akatori Сhapter One', 'akatoriсhapterone', '1.0.8', '', '', '')),
    ('reactor-tech%c2%b2-free-download-vi12/', None,
     ('Reactor Tech2', 'reactortech2', '', '', '', '')),
    ('the-legend-of-heroes-kuro-no-kiseki-%e2%85%b1-crimson-sin-free-download-vi12/', None,
     ('The Legend Of Heroes Kuro No Kiseki II Crimson Sin', 'thelegendofheroeskuronokisekiiicrimsonsin', '', '', '', '')),
    ('metal-gear-solid-%ce%b4-snake-eater-free-download-vi512/', None,
     ('Metal Gear Solid Δ Snake Eater', 'metalgearsolidδsnakeeater', '', '', '', '')),
    ('sengoku-dynasty-v1-1-0-1-hf-p2p-free-download/', None,
     ('Sengoku Dynasty', 'sengokudynasty', '1.1.0.1.hf', '', 'P2P', '')),
    ('chillquarium-v1-3-7-hf-free-download/', None,
     ('Chillquarium', 'chillquarium', '1.3.7.hf', '', '', '')),
    ('mudborne-v1-0-8-hf1-free-download/', None,
     ('Mudborne', 'mudborne', '1.0.8.hf1', '', '', '')),
    ('keeperrl-v1-0-hf4-free-download/', None,
     ('Keeperrl', 'keeperrl', '1.0.hf4', '', '', '')),
    ('car-mechanic-simulator-2021-v1-0-38-hf1-repack-free-download-vi501/', None,
     ('Car Mechanic Simulator 2021', 'carmechanicsimulator2021', '1.0.38.hf1', '', 'Repack', '')),
    ('no-rest-for-the-wicked-hotfix-4-early-access-free-download/', None,
     ('No Rest For The Wicked', 'norestforthewicked', '', '', '', '')),
    ('nickelodeon-all-star-brawl-2-v1-12-0-multi6-repack-free-download/', None,
     ('Nickelodeon All Star Brawl 2', 'nickelodeonallstarbrawl2', '1.12.0', '', 'Repack', '')),
    ('sonic-colors-ultimate-build-10078994-multi10-repack-free-download/', None,
     ('Sonic Colors', 'soniccolors', '', 'Ultimate', 'Repack', '10078994')),
    ('tales-of-kenzera-zau-multi10-repack-free-download/', None,
     ('Tales Of Kenzera Zau', 'talesofkenzerazau', '', '', 'Repack', '')),
    ('dynasty-warriors-origins-multi9-repack-free-download/', None,
     ('Dynasty Warriors Origins', 'dynastywarriorsorigins', '', '', 'Repack', '')),
    ('cant-revert-multi11-repack-free-download/', None,
     ('Cant Revert', 'cantrevert', '', '', 'Repack', '')),
    ('rising-star-2-multi4-tinyiso-free-download/', None,
     ('Rising Star 2', 'risingstar2', '', '', 'TINYISO', '')),
    ('rogue-fable-iv-build-17398306-free-download/', None,
     ('Rogue Fable IV', 'roguefableiv', '', '', '', '17398306')),
    ('anima-gate-of-memories-i-and-ii-remaster-rune-free-download/', None,
     ('Anima Gate Of Memories I And II Remaster', 'animagateofmemoriesiandiiremaster', '', '', 'RUNE', '')),
    ('ecstatica-ii-free-download-v94841/', None,
     ('Ecstatica II', 'ecstaticaii', '94841', '', '', '')),
    ('fatal-frame-ii-crimson-butterfly-remake-v1-03-03-p2p-free-download/', None,
     ('Fatal Frame II Crimson Butterfly Remake', 'fatalframeiicrimsonbutterflyremake', '1.03.03', '', 'P2P', '')),
    ('ultima-ii-v79958-free-download/', None,
     ('Ultima II', 'ultimaii', '79958', '', '', '')),
    ('remnant-ii-v451-008-p2p-free-download/', None,
     ('Remnant II', 'remnantii', '451.008', '', 'P2P', '')),
    ('nukitashi-2-append-dlc-tenoke-free-download/', None,
     ('Nukitashi 2 Append Dlc', 'nukitashi2appenddlc', '', '', 'TENOKE', '')),
    ('hollow-knight-soundtrack-edition-v1-5-78-11833a-free-download/', None,
     ('Hollow Knight', 'hollowknight', '1.5.78.11833a', 'Soundtrack Edition', '', '')),
    ('silent-hill-townfall-all-dlc-free-download-2/', None,
     ('Silent Hill Townfall', 'silenthilltownfall', '', '', '', '')),
    ('paradise-marsh-soundtrack-edition-tenoke-free-download/', None,
     ('Paradise Marsh', 'paradisemarsh', '', 'Soundtrack Edition', 'TENOKE', '')),
    ('lego-star-wars-the-skywalker-saga-free-download-inclu-all-dlc-v-vi512/', None,
     ('Lego Star Wars The Skywalker Saga', 'legostarwarstheskywalkersaga', '', '', '', '')),
    ('sakura-hime-free-download-dlc-uncensored-vi1/', None,
     ('Sakura Hime', 'sakurahime', '', 'Uncensored', '', '')),
    ('moms-help-part-1-3d-hentai-comic/', None,
     ('Moms Help Part 1 3d Hentai Comic', 'momshelppart13dhentaicomic', '', '', '', '')),
    ('iron-giantits-3d-comics/', None,
     ('Iron Giantits 3d Comics', 'irongiantits3dcomics', '', '', '', '')),
    ('gisela-chapter-1-gisela-alien-3d-adult-comic/', None,
     ('Gisela Chapter 1 Gisela Alien 3d Adult Comic', 'giselachapter1giselaalien3dadultcomic', '', '', '', '')),
    ('diablo-3-eternal-collection-free-downlaod-vi12/', None,
     ('Diablo 3 Eternal Collection', 'diablo3eternalcollection', '', '', '', '')),
    ('when-mom-gets-drunk-she-makes-mistakes-so-i-make-them-too/', None,
     ('When Mom Gets Drunk She Makes Mistakes So I Make Them Too', 'whenmomgetsdrunkshemakesmistakessoimakethemtoo', '', '', '', '')),
    ('milf-x-shota-edition/', None,
     ('Milf X', 'milfx', '', 'Shota Edition', '', '')),
    ('428-shibuya-scramble-v1-01-free-download/', None,
     ('428 Shibuya Scramble', '428shibuyascramble', '1.01', '', '', '')),
    ('7-days-to-die-v2-4-b5-p2p-free-download/', None,
     ('7 Days To Die', '7daystodie', '2.4.b5', '', 'P2P', '')),
    ('3000th-duel-free-download-vi1/', None,
     ('3000th Duel', '3000thduel', '', '', '', '')),
    ('100-wars-tenoke-free-download/', None,
     ('100 Wars', '100wars', '', '', 'TENOKE', '')),
    ('4d-golf-v1-1-5-p2p-free-download/', None,
     ('4d Golf', '4dgolf', '1.1.5', '', 'P2P', '')),
    ('1428-shadows-over-silesia-v1-1-34-free-download/', None,
     ('1428 Shadows Over Silesia', '1428shadowsoversilesia', '1.1.34', '', '', '')),
]


@pytest.mark.parametrize(("path", "heading", "expected"), REAL_PAGES,
                         ids=[row[0][:70] for row in REAL_PAGES])
def test_real_pages(path, heading, expected):
    parsed = parse_entry(heading or "", SOURCE + path, heading is not None)
    assert tuple(parsed[field] for field in FIELDS) == expected


def test_the_table_covers_about_150_real_pages_of_every_form():
    assert len(REAL_PAGES) >= 150
    verified = [row for row in REAL_PAGES if row[1] is not None]
    assert len(verified) >= 18


def test_every_007_first_light_page_of_the_brief_is_one_game():
    titles = [
        "007 First Light Build 23531465 HYPERVISOR-P2P Free Online Steam Games for PC",
        "007 First Light Deluxe Edition Free Download (v1.1.1)",
        "007 First Light Free Download (v1.3.2)",
        "007 First Light PC game via Direct Download Links & Torrent Files, DLCs and instantly Get "
        "pre-install Steam",
    ]
    parsed = [parse_title(t) for t in titles]
    assert {p["key"] for p in parsed} == {"007firstlight"}
    assert {p["game"] for p in parsed} == {"007 First Light"}
    assert parsed[0]["build"] == "23531465" and parsed[0]["group"] == "HYPERVISOR-P2P"
    assert parsed[1]["edition"] == "Deluxe Edition" and parsed[1]["version"] == "1.1.1"
    assert parsed[2]["version"] == "1.3.2"
    tenoke = parse_title("027-TENOKE Free Online Steam Games for PC")
    assert (tenoke["game"], tenoke["key"], tenoke["group"]) == ("027", "027", "TENOKE")


def test_a_verified_heading_and_its_slug_land_in_the_same_group():
    pairs = [
        ("Satisfactory Free Download (v1.2.3.1hf + Co-op)", "satisfactory-free-download/"),
        ("10mg Stroke v1.1.0 Free Online Steam Games for PC", "10mg-stroke-v1-1-0-free-download/"),
        ("ΔV: Rings of Saturn Free Download (v1.50.4 & ALL DLC)",
         "%ce%b4v-rings-of-saturn-free-download-vi1-vi12/"),
        ("Command & Conquer Remastered Collection Free Download",
         "command-and-conquer-remastered-collection-free-download/"),
        ("Nyakori’s Rabbit Doll Free Download", "nyakoris-rabbit-doll-free-download-vi1/"),
    ]
    for heading, path in pairs:
        verified = parse_entry(heading, SOURCE + path, True)
        guessed = parse_entry("anything", SOURCE + path, False)
        assert verified["key"] == guessed["key"], (heading, path)
        if guessed["version"]:
            assert verified["version"] == guessed["version"]


def test_real_title_words_stay_in_the_key():
    def key(text):
        return parse_title(text)["key"]

    base = key("Hollow Knight Free Download")
    for other in ("Hollow Knight Soundtrack", "Hollow Knight Silksong", "Hollow Knight II",
                  "Hollow Knight Demo", "Hollow Knight Modeler", "Hollow Knight Remastered",
                  "Hollow Knight VR"):
        assert key(other) != base, other
    assert key("Grand Theft Auto V") == "grandtheftautov"  # a Roman V is not a version marker
    assert key("Rune Factory 4 Special") == "runefactory4special"  # a group word at the start stays
    assert key("Build For Sale Simulator Build 20075983") == "buildforsalesimulator"


def test_editions_leave_the_key_but_are_kept():
    for text, edition in [
        ("Doom Eternal Deluxe Edition Build 20078587 Repack", "Deluxe Edition"),
        ("Dead Island Game Of The Year Edition", "Game Of The Year Edition"),
        ("Death Stranding Directors Cut v1.004", "Directors Cut"),
        ("The Binding Of Isaac Rebirth Complete Bundle", "Complete Bundle"),
        ("Zombie Girl Island Uncensored", "Uncensored"),
        ("Fallout 4 Anniversary Edition v1.11.159.0", "Anniversary Edition"),
    ]:
        parsed = parse_title(text)
        assert parsed["edition"] == edition, text
        assert "edition" not in parsed["key"] and "cut" not in parsed["key"][-3:]
    assert parse_title("Pac Man Championship Edition Dx")["key"] == "pacmanchampionshipeditiondx"


def test_slug_text_removes_the_site_suffixes():
    assert slug_text(SOURCE + "007-first-light-free-download-v1-1-0/") == "007 First Light V1 1 0"
    assert slug_text(SOURCE + "satisfactory-free-download-vi12/") == "Satisfactory"
    assert slug_text(SOURCE + "elin-build-20335648-free-download-2/") == "Elin Build 20335648"
    assert slug_text(SOURCE + "secret-government-free-download-v/") == "Secret Government"
    assert slug_text(SOURCE + "moms-help-part-1/") == "Moms Help Part 1"


def test_every_title_yields_a_non_empty_key():
    for text in ("Free Download", "(v1.0)", "TENOKE", "Repack Free Online Steam Games for PC", "-"):
        parsed = parse_title(text)
        assert isinstance(parsed["key"], str)
    assert parse_title("Free Download (v1.0) 027")["key"] == "027"
    assert parse_entry("", SOURCE + "free-download/", False)["key"]


def test_game_key_and_version_sort():
    assert game_key("Command & Conquer™: Red Alert®") == "commandandconquerredalert"
    assert game_key("Senua’s Saga: Hellblade II") == "senuassagahellbladeii"
    assert version_sort("1.10") > version_sort("1.9") > version_sort("1.2.3")
    assert version_sort("1.3.2") > version_sort("1.3.1hf")
    assert version_sort("1.0.2.0") > version_sort("1.0.hf4")  # Resident Evil 2 pages of the snapshot
    assert version_sort("1.0.8.hf1") > version_sort("1.0.8") and version_sort("0.7.053a") > version_sort("0.7.053")
    assert version_sort("2.0.11") > version_sort("2.0.8")
    assert version_sort("", "23685521") > version_sort("", "23531465")
    assert version_sort("1.0", "5") > version_sort("1.0")


def test_label_of():
    assert label_of({"version": "1.3.2", "build": "", "edition": ""}) == "v1.3.2"
    assert label_of({"version": "", "build": "23531465", "edition": ""}) == "Build 23531465"
    assert label_of({"version": "1.1.1", "build": "", "edition": "Deluxe Edition"}) == "v1.1.1 Deluxe Edition"
    assert label_of({"version": "", "build": "", "edition": ""}) == ""


def test_release_identity_schemes():
    assert release_identity("", "24971131") == ("build", "000024971131")
    assert release_identity("1.2", "500")[0] == "build"  # a build number wins when a page has both
    assert release_identity("20250317", "") == ("date", "20250317")
    assert release_identity("162837", "")[0] == "number"
    assert release_identity("1.3.2", "")[0] == "dotted" and release_identity("0.9.3p1", "")[0] == "dotted"
    assert release_identity("", "") == ("", "")
    assert release_identity("a7007c8f", "") == ("", "")
    assert release_identity("1.10", "")[1] > release_identity("1.9", "")[1]
    assert release_identity("", "101")[1] > release_identity("", "99")[1]

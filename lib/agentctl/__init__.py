


"""agentctl's code: real modules (2026-11-22, the owner: "make the parts real modules").

Each module imports the standard library and the modules before it in MODULES, explicitly, and nothing else: a name
is the module's own or imported. The entry (~/bin/agentctl) imports cli, the composition root: it wires what a module
must not import (`CurrentStore(process_store)`, the condition registry, ...) and holds main. cli's imports reach every module.

MODULES is every module in import order, each after every module it imports (devtools/placemodules.py writes it): the
manifest the quality tools (quality/typecheck.py) and the tests' view of the package (tests/agentctl_view.py) read.
"""
MODULES = ("caches", "procrunner", "conditionregistry", "escalationtable", "psparse", "govpool", "statefile",
           "selfcode", "statemachines", "storecalls", "clock", "filelock", "ids", "timefmt", "livepage", "holdgraph",
           "configfile", "knobread", "watchknobs", "tickknobs", "storeknobs", "storeauth", "redknobs", "blameknobs",
           "queueknobs", "govknobs", "fixerknobs", "leasetable", "offers", "cpu", "core", "texthash", "percentile",
           "tokenerrors", "landedtwin", "ghtally", "workflows", "claudefiles", "allowedpaths", "procs", "machine",
           "notifier", "launchd", "sdnotify", "policy", "backfillexact", "eventtrace", "statsrecords",
           "statsepisodes", "timeline", "checkrows", "networksignatures", "netretry", "classify", "causes",
           "eventrows", "backfill", "workflowcron", "fixchange", "entryfiles", "agewords", "runqueue", "gitrepo",
           "trailers", "repos", "buildview", "clones", "generated", "paths", "ghapp", "config", "fixerrecords",
           "actors", "live", "jvmreap", "beats", "livestream", "filelog", "waitingdir", "inboxentry", "escalations",
           "inbox", "sessionpaths", "govtickets", "govbudget", "pressure", "govusage", "govfits", "store",
           "eventreader", "timelinecmd", "landhold", "logrotate", "serverhousekeeping", "storetoken", "fixersession",
           "fixerenv", "testtmp", "queuehold", "procwatch", "clihandler", "queuerepo", "landstash",
           "fixerdispatchblock", "forgeapi", "forge", "gating", "joblog", "hookoutput", "deletions", "redrepos",
           "cistate", "gatesummary", "runverdict", "owned", "stats", "checkrunjobs", "ciruns", "context",
           "notifyurl", "redretired", "ciwhy", "redfixread", "outsideflows", "queuefailure", "onmain", "worktrees",
           "worktreelife", "fixerblockers", "runowners", "workflowdispatch", "lander", "conditions", "serverclone",
           "recordingpins", "queuestall", "processorlink", "batchitem", "blameopen", "selfci", "runexplain",
           "runsigs", "redrecord", "leases", "owners", "statusagents", "hostsleep", "redfixcheck", "redask",
           "alertroute", "ownerleases", "land", "generatedregen", "red", "tickservice", "stuckruns", "reverts",
           "issues", "alertclear", "alerts", "explorer", "conflicts", "sessionroll", "queueslots", "queue",
           "queuerecheck", "redfixes", "redland", "identitychange", "eventprojection", "changekind", "waiting",
           "queuesubmit", "gov", "checkslot", "govroute", "govcmd", "checkrun", "branches", "batchrun", "redseen",
           "reduntracked", "redblock", "cliops", "vendordrift", "inboxwait", "landedchange", "superseded", "park",
           "changerows", "changelap", "entrychecks", "queueinfra", "statusrender", "statusqueue", "syncsteps",
           "outboxflush", "regenholds", "redgate", "landsteps", "changefields", "redprobechecks", "redprobe",
           "processorloop", "serverreportsteps", "landcancel", "landrefusals", "landjoin", "landbaselinerun",
           "orphanreap", "laptoproleholder", "laptoprole", "remotestore", "tunnel", "storestate", "statusline",
           "processstore", "fixerland", "culpritfix", "fixerprompt", "cliprocess", "cliwiring", "statusheader",
           "statusstore", "syncplumbing", "syncwatches", "landstatusline", "escalationsession", "backlogbatchable",
           "overlapcheck", "batchselect", "batch", "landwatchlook", "landwatch", "queuerebase", "queuepushfailed",
           "queuepushrun", "queuegatewait", "queuepushtree", "queuediff", "queuepush", "batchpush", "batchcheck",
           "batchtick", "serverchangesteps", "sbtorphans", "maint", "cleanup", "queueuntil", "cleanuppass", "upkeep",
           "localrecheck", "cliselftest", "syncworktrees", "synclanding", "landbaselinecache", "landbaseline",
           "landcleared", "authorliveness", "redauthors", "redopen", "redearly", "redclaim", "heldlease",
           "fixerrecord", "fixerkeep", "fixerlaunch", "fixersessionrun", "fixeroutcome", "owner", "inboxacknowledge",
           "redquotawaits", "cirefresh", "invariantinputs", "invariantmachine", "redoffer", "redverify", "redcrash",
           "crashloop", "serverhousesteps", "redvault", "blame", "reddispatch", "fixerleases", "fixerlife",
           "ownerturn", "ownerkeep", "ownerturnend", "ownerturnstart", "ownerwinddown", "ownerclaim", "ownerwrapper",
           "ownerlaunch", "offerdispatch", "statusfamilies", "syncdispatch", "reddispatchcmd", "askreddecide", "ask",
           "tickstate", "blamerecords", "recovery", "netwatch", "tools", "changesubmit", "orphans", "orphanpass",
           "maintain", "cliprobesstore", "clihandlersmachine", "clihandlerstools", "syncmaintenance", "redleasecmds",
           "landrefusal", "landsync", "landsubmit", "landholdcmd", "landsynced", "landinfra", "queuecheck",
           "checkround", "redwaits", "redtickstage", "redtickobserve", "redtickprelude", "redtickopen", "redview",
           "reportholders", "gateexplain", "gaterows", "localreport", "outsidereport", "cireport", "ciwhycmd",
           "statusreds", "landnotlanded", "landverdict", "landpushstep", "statussections", "redcli", "redpending",
           "landchecksrun", "watchtick", "landfollow", "landnetwork", "landdryrun", "landdryprecheck", "landchecks",
           "landloop", "serverbatchsteps", "landawait", "inboxcli", "clihandlersrecords", "statusmachine", "status",
           "invariantduties", "reddiagnosis", "redhistory", "redlease", "redhold", "storemetrics", "redstep",
           "redtickstep", "redtick", "storeapi", "storecmd", "redtickothers", "redtickrun", "statuspage",
           "redstatus", "syncloop", "redcommands", "gatepublish", "servergatesteps", "serversteps", "processorsetup",
           "w1judge", "invariantw1", "landstatusentry", "landstatus", "landqueue", "landprecheck", "queueenter",
           "landuntil", "landqueued", "landworktree", "slots", "cliparserland", "cliparser", "clihandlerslanding",
           "tickloop", "tickcmd", "invariantreds", "invariants", "watchdog", "cliprobes", "cliregistry",
           "clihandlersloop", "clihandlers", "cli")

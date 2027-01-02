local ADDON_NAME = ...
WoWProgressTrackerDB = WoWProgressTrackerDB or {}

local locale = GetLocale()
local isSpanish = (locale == "esES" or locale == "esMX")
local L = isSpanish and {
    SAVED = "|cff00ff96[WoWProgressTracker]|r Guardado %s (Nv %d, %d oro). Misiones completadas: %d | Logros de cuenta: %d.",
    RELOAD_HINT = "|cff00ff96[WoWProgressTracker]|r Haz |cffffff00/reload|r o cierra sesion para escribir el archivo SavedVariables en disco.",
    RELOADING = "|cff00ff96[WoWProgressTracker]|r Recargando interfaz para guardar en disco...",
    COMBAT_BLOCK = "|cff00ff96[WoWProgressTracker]|r En combate no se puede recargar automaticamente. Haz |cffffff00/reload|r al salir de combate.",
} or {
    SAVED = "|cff00ff96[WoWProgressTracker]|r Saved %s (Lv %d, %d gold). Completed quests: %d | Account achievements: %d.",
    RELOAD_HINT = "|cff00ff96[WoWProgressTracker]|r Run |cffffff00/reload|r or log out to write the SavedVariables file to disk.",
    RELOADING = "|cff00ff96[WoWProgressTracker]|r Reloading UI to write data to disk...",
    COMBAT_BLOCK = "|cff00ff96[WoWProgressTracker]|r Cannot auto-reload during combat. Run |cffffff00/reload|r once combat ends.",
}

local frame = CreateFrame("Frame")
local scanPending = false

local function SafeCall(fn, ...)
    if type(fn) ~= "function" then
        return false
    end
    return pcall(fn, ...)
end

local function GetCharKey()
    local name = UnitName("player") or "Unknown"
    local realm = GetRealmName() or "Unknown"
    return name .. "-" .. realm
end

local function ScanBasicInfo()
    local name = UnitName("player")
    local realm = GetRealmName()
    local classLocalized, classFile = UnitClass("player")
    local raceLocalized, raceFile = UnitRace("player")
    local faction = UnitFactionGroup("player")
    local level = UnitLevel("player")
    local xp = UnitXP("player")
    local xpMax = UnitXPMax("player")
    local restedXP = GetXPExhaustion() or 0
    local isResting = IsResting() and true or false
    local moneyCopper = GetMoney() or 0
    local avgIlvl, equippedIlvl = 0, 0
    if GetAverageItemLevel then
        avgIlvl, equippedIlvl = GetAverageItemLevel()
    end
    local warMode = false
    if C_PvP and C_PvP.IsWarModeDesired then
        local ok, res = SafeCall(C_PvP.IsWarModeDesired)
        if ok then warMode = res and true or false end
    end

    return {
        name = name,
        realm = realm,
        class = classLocalized,
        classFile = classFile,
        race = raceLocalized,
        raceFile = raceFile,
        faction = faction,
        level = level,
        xp = xp,
        xpMax = xpMax,
        restedXP = restedXP,
        isResting = isResting,
        gold = math.floor(moneyCopper / 10000),
        copper = moneyCopper,
        ilvlAvg = math.floor((avgIlvl or 0) * 10) / 10,
        ilvlEquipped = math.floor((equippedIlvl or 0) * 10) / 10,
        warMode = warMode,
        zone = GetZoneText() or "",
        subZone = GetSubZoneText() or "",
        lastUpdated = date("%Y-%m-%d %H:%M:%S"),
        timestamp = time(),
    }
end

local function ScanProfessions()
    local result = {
        primary = {},
        skillLines = {},
    }

    if GetProfessions and GetProfessionInfo then
        local prof1, prof2, arch, fish, cook = GetProfessions()
        local slots = { prof1, prof2, arch, fish, cook }
        for _, idx in ipairs(slots) do
            if idx then
                local name, _, skillLevel, maxSkillLevel, _, _, skillLine = GetProfessionInfo(idx)
                if name then
                    table.insert(result.primary, {
                        name = name,
                        skillLevel = skillLevel,
                        maxSkillLevel = maxSkillLevel,
                        skillLineID = skillLine,
                    })
                end
            end
        end
    end

    if C_TradeSkillUI and C_TradeSkillUI.GetAllProfessionTradeSkillLines then
        local ok, lines = SafeCall(C_TradeSkillUI.GetAllProfessionTradeSkillLines)
        if ok and type(lines) == "table" then
            for _, skillLineID in ipairs(lines) do
                local okInfo, info = SafeCall(C_TradeSkillUI.GetProfessionInfoBySkillLineID, skillLineID)
                if okInfo and type(info) == "table" and info.skillLevel and info.skillLevel > 0 then
                    local entry = {
                        skillLineID = skillLineID,
                        professionName = info.professionName or info.parentProfessionName or "",
                        skillLevel = info.skillLevel,
                        maxSkillLevel = info.maxSkillLevel,
                    }

                    if C_TradeSkillUI.GetConcentrationCurrencyID and C_CurrencyInfo and C_CurrencyInfo.GetCurrencyInfo then
                        local okCurID, concCurrencyID = SafeCall(C_TradeSkillUI.GetConcentrationCurrencyID, skillLineID)
                        if okCurID and concCurrencyID and concCurrencyID > 0 then
                            local okCur, curInfo = SafeCall(C_CurrencyInfo.GetCurrencyInfo, concCurrencyID)
                            if okCur and type(curInfo) == "table" then
                                entry.concentration = curInfo.quantity or 0
                                entry.concentrationMax = curInfo.maxQuantity or 0
                            end
                        end
                    end

                    table.insert(result.skillLines, entry)
                end
            end
        end
    end

    return result
end

local function GetFactionByIDCompat(factionID)
    if C_Reputation and C_Reputation.GetFactionDataByID then
        local ok, data = SafeCall(C_Reputation.GetFactionDataByID, factionID)
        if ok and type(data) == "table" then
            return {
                factionID = factionID,
                name = data.name,
                reaction = data.reaction,
                currentStanding = data.currentStanding,
                nextThreshold = data.nextReactionThreshold,
                atBottom = data.currentReactionThreshold,
            }
        end
    elseif GetFactionInfoByID then
        local name, _, standingID, barMin, barMax, barValue = GetFactionInfoByID(factionID)
        if name then
            return {
                factionID = factionID,
                name = name,
                reaction = standingID,
                currentStanding = barValue,
                nextThreshold = barMax,
                atBottom = barMin,
            }
        end
    end
    return nil
end

local function ScanReputations()
    local reps = {}
    local seen = {}

    if C_Reputation and C_Reputation.GetNumFactions and C_Reputation.GetFactionDataByIndex then
        local num = C_Reputation.GetNumFactions()
        for i = 1, num do
            local ok, data = SafeCall(C_Reputation.GetFactionDataByIndex, i)
            if ok and type(data) == "table" and not data.isHeader and data.factionID and data.factionID > 0 then
                seen[data.factionID] = true
                local entry = {
                    factionID = data.factionID,
                    name = data.name,
                    reaction = data.reaction,
                    currentStanding = data.currentStanding,
                    nextThreshold = data.nextReactionThreshold,
                    atBottom = data.currentReactionThreshold,
                }
                if C_MajorFactions and C_MajorFactions.GetMajorFactionData then
                    local okMaj, maj = SafeCall(C_MajorFactions.GetMajorFactionData, data.factionID)
                    if okMaj and type(maj) == "table" and maj.renownLevel then
                        entry.renownLevel = maj.renownLevel
                    end
                end
                table.insert(reps, entry)
            end
        end
    elseif GetNumFactions and GetFactionInfo then
        local num = GetNumFactions()
        for i = 1, num do
            local name, _, standingID, barMin, barMax, barValue, _, _, isHeader, _, _, _, _, factionID = GetFactionInfo(i)
            if name and not isHeader and factionID and factionID > 0 then
                seen[factionID] = true
                table.insert(reps, {
                    factionID = factionID,
                    name = name,
                    reaction = standingID,
                    currentStanding = barValue,
                    nextThreshold = barMax,
                    atBottom = barMin,
                })
            end
        end
    end

    -- Asegurar reputaciones clave de Balance of Power aunque esten colapsadas
    local keyFactions = { 1900, 1948, 1859 } -- Corte de Farondis, Valarjar, Caidos de la Noche
    for _, fid in ipairs(keyFactions) do
        if not seen[fid] then
            local data = GetFactionByIDCompat(fid)
            if data then
                table.insert(reps, data)
            end
        end
    end

    return reps
end

local function ScanQuests()
    local active = {}
    local completedStr = ""
    local completedCount = 0

    if C_QuestLog then
        if C_QuestLog.GetNumQuestLogEntries and C_QuestLog.GetInfo then
            local numEntries = C_QuestLog.GetNumQuestLogEntries()
            for i = 1, numEntries do
                local ok, info = SafeCall(C_QuestLog.GetInfo, i)
                if ok and type(info) == "table" and not info.isHeader and info.questID and info.questID > 0 then
                    table.insert(active, {
                        questID = info.questID,
                        title = info.title,
                        level = info.level,
                        isComplete = C_QuestLog.IsComplete and C_QuestLog.IsComplete(info.questID) or false,
                    })
                end
            end
        end

        if C_QuestLog.GetAllCompletedQuestIDs then
            local ok, ids = SafeCall(C_QuestLog.GetAllCompletedQuestIDs)
            if ok and type(ids) == "table" then
                completedCount = #ids
                local strIds = {}
                for i, qid in ipairs(ids) do
                    strIds[i] = tostring(qid)
                end
                completedStr = table.concat(strIds, ",")
            end
        end
    end

    local powerWithinDone = false
    local balanceFinalDone = false
    if C_QuestLog and C_QuestLog.IsQuestFlaggedCompleted then
        powerWithinDone = C_QuestLog.IsQuestFlaggedCompleted(43496) and true or false
        balanceFinalDone = C_QuestLog.IsQuestFlaggedCompleted(43533) and true or false
    end

    return {
        active = active,
        completedCount = completedCount,
        completedIDs = completedStr,
        balanceOfPower = {
            powerWithinCompleted = powerWithinDone,
            finalQuestCompleted = balanceFinalDone,
        },
    }
end

local function ScanSavedInstances()
    local instances = {}
    if GetNumSavedInstances and GetSavedInstanceInfo then
        local num = GetNumSavedInstances()
        for i = 1, num do
            local name, id, reset, difficulty, locked, extended, _, isRaid, maxPlayers, difficultyName, numEncounters, encounterProgress = GetSavedInstanceInfo(i)
            if name and (locked or extended) then
                table.insert(instances, {
                    name = name,
                    id = id,
                    resetSeconds = reset,
                    difficulty = difficulty,
                    difficultyName = difficultyName,
                    locked = locked,
                    extended = extended,
                    isRaid = isRaid,
                    maxPlayers = maxPlayers,
                    progress = (encounterProgress or 0) .. "/" .. (numEncounters or 0),
                })
            end
        end
    end
    return instances
end

local function ScanCurrencies()
    local currencies = {}
    if C_CurrencyInfo and C_CurrencyInfo.GetCurrencyListSize and C_CurrencyInfo.GetCurrencyListInfo then
        local size = C_CurrencyInfo.GetCurrencyListSize()
        for i = 1, size do
            local ok, info = SafeCall(C_CurrencyInfo.GetCurrencyListInfo, i)
            if ok and type(info) == "table" and not info.isHeader and info.name and (info.quantity or 0) > 0 then
                local curID = nil
                if C_CurrencyInfo.GetCurrencyListLink then
                    local okLink, link = SafeCall(C_CurrencyInfo.GetCurrencyListLink, i)
                    if okLink and link then
                        curID = tonumber(link:match("currency:(%d+)"))
                    end
                end
                table.insert(currencies, {
                    currencyID = curID,
                    name = info.name,
                    quantity = info.quantity,
                    maxQuantity = info.maxQuantity,
                })
            end
        end
    end
    return currencies
end

local function ScanAccountData()
    local completedAch = {}
    local achCount = 0

    if GetCategoryList and GetCategoryNumAchievements and GetAchievementInfo then
        local categories = GetCategoryList()
        local seenAch = {}
        for _, catID in ipairs(categories) do
            local num = GetCategoryNumAchievements(catID)
            for i = 1, num do
                local id, _, _, completed = GetAchievementInfo(catID, i)
                if id and completed and not seenAch[id] then
                    seenAch[id] = true
                    achCount = achCount + 1
                    table.insert(completedAch, tostring(id))
                end
            end
        end
    end

    local improvingOnHistory = false
    if GetAchievementInfo then
        local _, _, _, completed = GetAchievementInfo(10459)
        improvingOnHistory = completed and true or false
    end

    local mountsCollected = 0
    if C_MountJournal and C_MountJournal.GetMountIDs and C_MountJournal.GetMountInfoByID then
        local ok, mountIDs = SafeCall(C_MountJournal.GetMountIDs)
        if ok and type(mountIDs) == "table" then
            for _, mID in ipairs(mountIDs) do
                local _, _, _, _, _, _, _, _, _, _, isCollected = C_MountJournal.GetMountInfoByID(mID)
                if isCollected then
                    mountsCollected = mountsCollected + 1
                end
            end
        end
    end

    local toysCollected = 0
    if C_ToyBox and C_ToyBox.GetNumLearnedDisplayedToys then
        local ok, cnt = SafeCall(C_ToyBox.GetNumLearnedDisplayedToys)
        if ok and cnt then toysCollected = cnt end
    end

    local totalGold = 0
    if WoWProgressTrackerDB.characters then
        for _, cdata in pairs(WoWProgressTrackerDB.characters) do
            if cdata.basic and cdata.basic.gold then
                totalGold = totalGold + cdata.basic.gold
            end
        end
    end

    local version, build = GetBuildInfo()

    return {
        lastUpdated = date("%Y-%m-%d %H:%M:%S"),
        lastCharacter = GetCharKey(),
        gameVersion = version,
        gameBuild = build,
        totalTrackedGold = totalGold,
        mountsCollected = mountsCollected,
        toysCollected = toysCollected,
        improvingOnHistory = improvingOnHistory,
        completedAchievementsCount = achCount,
        completedAchievementsIDs = table.concat(completedAch, ","),
    }
end

local function ScanContainerList(bagIDs)
    local itemsByID = {}
    if not (C_Container and C_Container.GetContainerNumSlots and C_Container.GetContainerItemInfo) then
        return {}
    end

    for _, bagID in ipairs(bagIDs) do
        if bagID then
            local okSlots, numSlots = SafeCall(C_Container.GetContainerNumSlots, bagID)
            if okSlots and numSlots and numSlots > 0 then
                for slot = 1, numSlots do
                    local okInfo, info = SafeCall(C_Container.GetContainerItemInfo, bagID, slot)
                    if okInfo and type(info) == "table" and info.itemID then
                        local id = info.itemID
                        local count = info.stackCount or 1
                        if not itemsByID[id] then
                            local itemName = nil
                            if C_Item and C_Item.GetItemNameByID then
                                local okName, n = SafeCall(C_Item.GetItemNameByID, id)
                                if okName then itemName = n end
                            end
                            if not itemName and info.hyperlink then
                                itemName = info.hyperlink:match("%[(.-)%]")
                            end
                            itemsByID[id] = {
                                itemID = id,
                                name = itemName or ("Item " .. tostring(id)),
                                count = 0,
                                quality = info.quality,
                            }
                        end
                        itemsByID[id].count = itemsByID[id].count + count
                    end
                end
            end
        end
    end

    local list = {}
    for _, entry in pairs(itemsByID) do
        table.insert(list, entry)
    end
    table.sort(list, function(a, b) return a.count > b.count end)
    return list
end

local function ScanBankAndWarband()
    WoWProgressTrackerDB = WoWProgressTrackerDB or {}
    WoWProgressTrackerDB.characters = WoWProgressTrackerDB.characters or {}
    WoWProgressTrackerDB.account = WoWProgressTrackerDB.account or {}

    local charKey = GetCharKey()
    WoWProgressTrackerDB.characters[charKey] = WoWProgressTrackerDB.characters[charKey] or {}

    -- Banco del personaje (tabs 11.2+ o bolsas clasicas)
    local charBankBags = {}
    if Enum and Enum.BagIndex then
        for i = 1, 6 do
            local tab = Enum.BagIndex["CharacterBankTab_" .. i]
            if tab then table.insert(charBankBags, tab) end
        end
        if #charBankBags == 0 then
            if Enum.BagIndex.Bank then table.insert(charBankBags, Enum.BagIndex.Bank) end
            for i = 1, 7 do
                local b = Enum.BagIndex["BankBag_" .. i]
                if b then table.insert(charBankBags, b) end
            end
        end
    end

    WoWProgressTrackerDB.characters[charKey].bank = {
        lastUpdated = date("%Y-%m-%d %H:%M:%S"),
        items = ScanContainerList(charBankBags),
    }

    -- Banco de Banda Guerrera (objetos y oro)
    local warbandBags = {}
    if Enum and Enum.BagIndex then
        for i = 1, 5 do
            local tab = Enum.BagIndex["AccountBankTab_" .. i]
            if tab then table.insert(warbandBags, tab) end
        end
    end

    local warbandGold = WoWProgressTrackerDB.account.warbandGold or 0
    if C_Bank and C_Bank.FetchDepositedMoney and Enum and Enum.BankType and Enum.BankType.Account then
        local okMoney, copper = SafeCall(C_Bank.FetchDepositedMoney, Enum.BankType.Account)
        if okMoney and copper then
            warbandGold = math.floor(copper / 10000)
        end
    end

    WoWProgressTrackerDB.account.warbandGold = warbandGold
    WoWProgressTrackerDB.account.warbandBank = {
        lastUpdated = date("%Y-%m-%d %H:%M:%S"),
        items = ScanContainerList(warbandBags),
    }
end

local function RunCharacterScan()
    -- Durante logout/cierre WoW devuelve 0/vacio en varias APIs; no sobrescribir datos validos
    local lvl = UnitLevel("player") or 0
    if lvl <= 0 then
        return
    end

    WoWProgressTrackerDB = WoWProgressTrackerDB or {}
    WoWProgressTrackerDB.characters = WoWProgressTrackerDB.characters or {}

    local charKey = GetCharKey()
    local prev = WoWProgressTrackerDB.characters[charKey] or {}
    local existingBank = prev.bank
    local quests = ScanQuests()
    if (quests.completedCount or 0) == 0 and prev.quests and (prev.quests.completedCount or 0) > 0 then
        quests.completedCount = prev.quests.completedCount
        quests.completedIDs = prev.quests.completedIDs
        quests.balanceOfPower = prev.quests.balanceOfPower
    end

    local basic = ScanBasicInfo()
    if (basic.gold or 0) == 0 and (basic.ilvlAvg or 0) == 0 and prev.basic and (prev.basic.ilvlAvg or 0) > 0 then
        return
    end

    WoWProgressTrackerDB.characters[charKey] = {
        basic = basic,
        professions = ScanProfessions(),
        reputations = ScanReputations(),
        quests = quests,
        savedInstances = ScanSavedInstances(),
        currencies = ScanCurrencies(),
        bank = existingBank,
    }
end

local function RunFullScan(verbose, skipReloadHint)
    RunCharacterScan()
    WoWProgressTrackerDB.account = ScanAccountData()

    if verbose then
        local charKey = GetCharKey()
        local charData = WoWProgressTrackerDB.characters[charKey]
        print(string.format(
            L.SAVED,
            charKey,
            charData.basic.level or 0,
            charData.basic.gold or 0,
            charData.quests.completedCount or 0,
            WoWProgressTrackerDB.account.completedAchievementsCount or 0
        ))
        if not skipReloadHint then
            print(L.RELOAD_HINT)
        end
    end
end

local hasScannedThisSession = false
local isBankOpen = false
local bankScanPending = false
local charScanPending = false

local function ScheduleBankScan()
    if bankScanPending then return end
    bankScanPending = true
    C_Timer.After(0.5, function()
        bankScanPending = false
        if isBankOpen then
            ScanBankAndWarband()
        end
    end)
end

local function ScheduleCharScan(delay)
    if charScanPending then return end
    charScanPending = true
    C_Timer.After(delay or 5, function()
        charScanPending = false
        RunCharacterScan()
    end)
end

frame:RegisterEvent("PLAYER_ENTERING_WORLD")
frame:RegisterEvent("PLAYER_LOGOUT")
frame:RegisterEvent("BANKFRAME_OPENED")
frame:RegisterEvent("BANKFRAME_CLOSED")
frame:RegisterEvent("BAG_UPDATE_DELAYED")
frame:RegisterEvent("QUEST_TURNED_IN")
frame:RegisterEvent("PLAYER_LEVEL_UP")
frame:RegisterEvent("PLAYER_MONEY")

frame:SetScript("OnEvent", function(_, event)
    if event == "PLAYER_ENTERING_WORLD" then
        if not hasScannedThisSession then
            hasScannedThisSession = true
            C_Timer.After(4, function()
                RunCharacterScan()
            end)
        end
    elseif event == "QUEST_TURNED_IN" or event == "PLAYER_LEVEL_UP" or event == "PLAYER_MONEY" then
        ScheduleCharScan(3)
    elseif event == "BANKFRAME_OPENED" then
        isBankOpen = true
        ScheduleBankScan()
    elseif event == "BANKFRAME_CLOSED" then
        isBankOpen = false
    elseif event == "BAG_UPDATE_DELAYED" then
        if isBankOpen then
            ScheduleBankScan()
        end
    elseif event == "PLAYER_LOGOUT" then
        WoWProgressTrackerDB = WoWProgressTrackerDB or {}
        local prevAccount = WoWProgressTrackerDB.account or {}
        local prevBank = prevAccount.warbandBank
        local prevWarbandGold = prevAccount.warbandGold
        local nextAccount = ScanAccountData()
        if (nextAccount.completedAchievementsCount or 0) == 0 and (prevAccount.completedAchievementsCount or 0) > 0 then
            nextAccount.completedAchievementsCount = prevAccount.completedAchievementsCount
            nextAccount.completedAchievementsIDs = prevAccount.completedAchievementsIDs
            nextAccount.improvingOnHistory = prevAccount.improvingOnHistory
        end
        if (nextAccount.mountsCollected or 0) == 0 and (prevAccount.mountsCollected or 0) > 0 then
            nextAccount.mountsCollected = prevAccount.mountsCollected
        end
        WoWProgressTrackerDB.account = nextAccount
        WoWProgressTrackerDB.account.warbandBank = prevBank
        WoWProgressTrackerDB.account.warbandGold = prevWarbandGold
    end
end)

SLASH_WOWPROGRESSTRACKER1 = "/wpt"
SLASH_WOWPROGRESSTRACKER2 = "/exportar"
SLASH_WOWPROGRESSTRACKER3 = "/export"
SlashCmdList["WOWPROGRESSTRACKER"] = function(msg)
    local arg = type(msg) == "string" and msg:match("^%s*(.-)%s*$"):lower() or ""
    if arg == "noreload" then
        RunFullScan(true, false)
        return
    end

    RunFullScan(true, true)
    if InCombatLockdown and InCombatLockdown() then
        print(L.COMBAT_BLOCK)
        return
    end

    print(L.RELOADING)
    if C_UI and C_UI.Reload then
        C_UI.Reload()
    elseif ReloadUI then
        ReloadUI()
    end
end

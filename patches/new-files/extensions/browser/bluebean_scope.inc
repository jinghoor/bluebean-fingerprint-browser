// Compiled in extensions/browser/user_script_loader.cc. Keep UI-only lookups
// out of the renderer and resolve ownership from the fixed partition, including
// when the environment is open in a background window.
#include "extensions/browser/bluebean_scope.h"

#include "content/public/browser/browser_context.h"
#include "content/public/browser/render_frame_host.h"
#include "content/public/browser/security_principal.h"
#include "content/public/browser/site_instance.h"
#include "content/public/browser/storage_partition.h"
#include "content/public/browser/storage_partition_config.h"
#include "content/public/browser/web_contents.h"
#include "extensions/browser/extension_prefs.h"

namespace extensions::bluebean {
namespace {

OwnerResolver resolve_owner = nullptr;
TabResolver resolve_tab = nullptr;

const base::ListValue* Selection(content::BrowserContext* context,
                                 const std::string& id) {
  if (!context || id.empty()) {
    return nullptr;
  }
  auto* prefs = ExtensionPrefs::Get(context);
  return prefs ? prefs->ReadPrefAsList(id, kEnvironmentPref) : nullptr;
}

bool Matches(content::BrowserContext* context,
             const base::ListValue& selection,
             const content::StoragePartitionConfig& config) {
  if (!resolve_owner || config.is_default() ||
      config.partition_domain() != "env" ||
      !config.partition_name().starts_with("env-")) {
    return false;
  }
  const std::string env = resolve_owner(context, config.partition_name().substr(4));
  if (env.empty()) {
    return false;
  }
  for (const base::Value& entry : selection) {
    if (entry.is_string() && entry.GetString() == env) {
      return true;
    }
  }
  return false;
}

bool MatchesPage(const base::ListValue& selection, content::WebContents* page) {
  if (!page || page->IsBeingDestroyed() || !page->GetSiteInstance()) {
    return false;
  }
  return Matches(page->GetBrowserContext(), selection,
                 page->GetSiteInstance()->GetSecurityPrincipal()
                     .GetStoragePartitionConfig());
}

bool MatchesTab(content::BrowserContext* context,
                const base::ListValue& selection,
                int tab) {
  return resolve_tab && (tab >= 0 || tab == kActiveTab) &&
         MatchesPage(selection, resolve_tab(context, tab));
}

bool MatchesIds(content::BrowserContext* context,
                const base::ListValue& selection,
                const base::Value& value) {
  if (value.is_int()) {
    return MatchesTab(context, selection, value.GetInt());
  }
  if (value.is_list()) {
    for (const auto& item : value.GetList()) {
      if (!item.is_int() || !MatchesTab(context, selection, item.GetInt())) {
        return false;
      }
    }
  }
  return true;
}

bool MatchesDetails(content::BrowserContext* context,
                    const base::ListValue& selection,
                    const base::DictValue& details) {
  for (auto key : {"tabId", "tabIds", "sourceTabId", "targetTabId",
                   "openerTabId", "replacedTabId", "consumerTabId"}) {
    if (const auto* value = details.Find(key);
        value && !MatchesIds(context, selection, *value)) {
      return false;
    }
  }
  return true;
}

}  // namespace

void SetResolvers(OwnerResolver owner, TabResolver tab) {
  resolve_owner = owner;
  resolve_tab = tab;
}

bool AllowsPartition(content::BrowserContext* context,
                     const std::string& id,
                     const content::StoragePartitionConfig& config) {
  const auto* selection = Selection(context, id);
  return !selection || Matches(context, *selection, config);
}

bool AllowsPage(content::WebContents* page, const std::string& id) {
  if (!page) {
    return false;
  }
  const auto* selection = Selection(page->GetBrowserContext(), id);
  return !selection || MatchesPage(*selection, page);
}

bool AllowsTab(content::BrowserContext* context, const std::string& id, int tab_id) {
  const auto* selection = Selection(context, id);
  return !selection || MatchesTab(context, *selection, tab_id);
}

bool AllowsCall(content::BrowserContext* context,
                const std::string& id,
                content::RenderFrameHost* sender,
                std::string_view method,
                const base::ListValue& args) {
  const auto* selection = Selection(context, id);
  if (!selection) {
    return true;
  }
  if (sender && !MatchesPage(*selection, content::WebContents::FromRenderFrameHost(sender))) {
    return false;
  }

  // Validate tab-specific API targets, including multi-tab calls, before an
  // extension function can process the first item of a batch.
  if (!method.starts_with("tabs.") && !method.starts_with("scripting.") &&
      !method.starts_with("webNavigation.") && !method.starts_with("tabCapture.") &&
      !method.starts_with("action.") && !method.starts_with("sidePanel.") &&
      !method.starts_with("debugger.") && !method.starts_with("userScripts.") &&
      !method.starts_with("pageCapture.") && !method.starts_with("windows.") &&
      !method.starts_with("browserAction.") && !method.starts_with("pageAction.")) {
    return true;
  }
  for (const auto& arg : args) {
    if (!arg.is_dict()) {
      continue;
    }
    const auto& details = arg.GetDict();
    if (!MatchesDetails(context, *selection, details)) {
      return false;
    }
    if (const auto* target = details.FindDict("target");
        target && !MatchesDetails(context, *selection, *target)) {
      return false;
    }
    if (method.starts_with("debugger.") && details.contains("targetId") &&
        !details.contains("tabId")) {
      return false;
    }
  }
  if (method == "tabs.query" || method == "tabs.getCurrent") {
    return true;  // Query results are scoped per candidate, not per active tab.
  }
  if (method == "debugger.getTargets" || method == "tabs.highlight") {
    return false;  // Profile-wide targets and tab indices have no stable owner.
  }
  if (method == "tabs.captureVisibleTab" || method == "tabs.getSelected" ||
      method == "tabs.getAllInWindow" || method == "tabs.create" ||
      method == "tabCapture.capture" || method == "action.openPopup" ||
      method == "browserAction.openPopup") {
    return MatchesTab(context, *selection, kActiveTab);
  }
  if (method.starts_with("tabs.") || method.starts_with("pageAction.") ||
      method.starts_with("action.") || method.starts_with("browserAction.")) {
    if (!args.empty() && (args[0].is_int() || args[0].is_list())) {
      return MatchesIds(context, *selection, args[0]);
    }
    if (method.starts_with("tabs.") && method != "tabs.group") {
      return MatchesTab(context, *selection, kActiveTab);
    }
  }
  return true;
}

bool AllowsEvent(content::BrowserContext* context,
                 const std::string& id,
                 std::string_view name,
                 const base::ListValue& args) {
  const bool tabs_event = name.starts_with("tabs.");
  if (!tabs_event && !name.starts_with("webNavigation.") &&
      !name.starts_with("action.") && !name.starts_with("browserAction.") &&
      !name.starts_with("pageAction.") && !name.starts_with("contextMenus.") &&
      !name.starts_with("commands.")) {
    return true;
  }
  const auto* selection = Selection(context, id);
  if (!selection) {
    return true;
  }
  bool has_tab = false;
  for (const auto& arg : args) {
    if (tabs_event && arg.is_int()) {
      if (!MatchesTab(context, *selection, arg.GetInt())) {
        return false;
      }
      has_tab = true;
    } else if (arg.is_dict()) {
      const auto& details = arg.GetDict();
      if (!MatchesDetails(context, *selection, details)) {
        return false;
      }
      if (auto tab_id = details.FindInt("id"); tab_id && details.contains("windowId")) {
        if (!MatchesTab(context, *selection, *tab_id)) {
          return false;
        }
        has_tab = true;
      }
      has_tab |= details.contains("tabId") || details.contains("tabIds");
    }
  }
  return has_tab || MatchesTab(context, *selection, kActiveTab);
}

}  // namespace extensions::bluebean

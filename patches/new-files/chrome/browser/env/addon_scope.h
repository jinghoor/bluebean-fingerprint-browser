// Shared by the trusted extensions WebUI and the BlueBean management bridge.
#ifndef CHROME_BROWSER_ENV_ADDON_SCOPE_H_
#define CHROME_BROWSER_ENV_ADDON_SCOPE_H_

#include <set>
#include <string>
#include <utility>

#include "base/values.h"
#include "chrome/browser/env/env_manager.h"
#include "chrome/browser/env/env_profile.h"
#include "chrome/browser/extensions/api/developer_private/developer_private_api.h"
#include "chrome/browser/profiles/profile.h"
#include "extensions/browser/bluebean_scope.h"
#include "extensions/browser/extension_prefs.h"
#include "extensions/browser/extension_registry.h"
#include "extensions/browser/extension_system.h"
#include "extensions/browser/extension_user_script_loader.h"
#include "extensions/browser/management_policy.h"
#include "extensions/browser/user_script_manager.h"
#include "extensions/common/extension.h"
#include "extensions/common/manifest.h"

namespace env::addons {

inline bool IsVisible(const extensions::Extension& item) {
  return item.is_extension() &&
         !extensions::Manifest::IsComponentLocation(item.location());
}

inline bool CanModify(Profile* profile, const extensions::Extension& item) {
  if (!IsVisible(item) || extensions::Manifest::IsPolicyLocation(item.location()) ||
      profile->IsChild() || profile->IsOffTheRecord()) {
    return false;
  }
  auto* system = extensions::ExtensionSystem::Get(profile);
  auto* policy = system ? system->management_policy() : nullptr;
  return policy && policy->UserMayModifySettings(&item, nullptr);
}

inline base::ListValue Environments(Profile* profile) {
  base::ListValue environments;
  for (const auto& spec : EnvManager::GetForProfile(profile)->envs()) {
    if (!spec.ua_parent.empty() || spec.env_id.empty()) {
      continue;
    }
    base::DictValue item;
    item.Set("id", spec.env_id);
    item.Set("name", spec.display_name.empty() ? spec.env_id : spec.display_name);
    environments.Append(std::move(item));
  }
  return environments;
}

inline base::Value ReadScope(Profile* profile, const std::string& id) {
  const auto* selected = extensions::ExtensionPrefs::Get(profile)->ReadPrefAsList(
      id, extensions::bluebean::kEnvironmentPref);
  return selected ? base::Value(selected->Clone()) : base::Value();
}

// Compare the previous selection on the UI thread. An obsolete edit, an
// unknown environment or an invalid list must never expand an extension's scope.
inline std::string UpdateScope(Profile* profile,
                               const std::string& id,
                               const base::Value& before,
                               const base::Value& after) {
  using namespace extensions;
  auto* registry = ExtensionRegistry::Get(profile);
  auto* prefs = ExtensionPrefs::Get(profile);
  const auto* extension = registry->GetInstalledExtension(id);
  if (!extension || !CanModify(profile, *extension)) {
    return "此扩展已移除，或由管理员统一管理。";
  }
  if (ReadScope(profile, id) != before) {
    return "应用范围已在其他页面修改，请重新打开设置。";
  }
  if (!after.is_none()) {
    if (!after.is_list() || after.GetList().empty()) {
      return "请至少选择一个可用环境，或选择全部环境。";
    }
    std::set<std::string> available;
    for (const auto& entry : EnvManager::GetForProfile(profile)->envs()) {
      if (entry.ua_parent.empty() && !entry.env_id.empty()) {
        available.insert(entry.env_id);
      }
    }
    for (const auto& value : after.GetList()) {
      if (!value.is_string() || !available.erase(value.GetString())) {
        return "环境列表已改变，请重新打开设置并选择。";
      }
    }
  }
  if (before == after) {
    return {};
  }
  if (after.is_none()) {
    prefs->UpdateExtensionPref(id, bluebean::kEnvironmentPref, std::nullopt);
  } else {
    prefs->UpdateExtensionPref(id, bluebean::kEnvironmentPref, after.Clone());
  }
  if (registry->enabled_extensions().GetByID(id)) {
    auto* scripts = ExtensionSystem::Get(profile)->user_script_manager();
    if (scripts) {
      scripts->GetUserScriptLoaderForExtension(id)->RefreshBlueBeanScope();
    }
  }
  // Wake every open chrome://extensions page, including a background tab.
  if (auto* api = DeveloperPrivateAPI::Get(profile)) {
    if (auto* router = api->developer_private_event_router()) {
      router->OnExtensionConfigurationChanged(id);
    }
  }
  return {};
}

}  // namespace env::addons
#endif  // CHROME_BROWSER_ENV_ADDON_SCOPE_H_

// Browser-owned extension operations for BlueBean. This entry point is only
// reachable through the product's authenticated loopback AutomationServer.
#ifndef CHROME_BROWSER_ENV_ADDON_MANAGEMENT_H_
#define CHROME_BROWSER_ENV_ADDON_MANAGEMENT_H_

#include <string>
#include <utility>

#include "base/files/file_path.h"
#include "base/functional/bind.h"
#include "base/functional/callback_helpers.h"
#include "base/strings/string_number_conversions.h"
#include "base/strings/utf_string_conversions.h"
#include "base/time/time.h"
#include "chrome/browser/env/addon_scope.h"
#include "chrome/browser/extensions/api/developer_private/profile_info_generator.h"
#include "chrome/browser/extensions/extension_management.h"
#include "chrome/browser/extensions/extension_tab_util.h"
#include "chrome/browser/ui/browser_window/public/browser_window_interface.h"
#include "chrome/browser/ui/extensions/extensions_container.h"
#include "chrome/browser/ui/navigator/browser_navigator.h"
#include "chrome/browser/ui/navigator/browser_navigator_params.h"
#include "chrome/browser/ui/tabs/tab_strip_model.h"
#include "chrome/common/pref_names.h"
#include "components/crx_file/id_util.h"
#include "components/prefs/pref_service.h"
#include "content/public/browser/web_contents.h"
#include "extensions/browser/extension_action.h"
#include "extensions/browser/extension_action_manager.h"
#include "extensions/browser/extension_registrar.h"
#include "extensions/browser/icon_util.h"
#include "extensions/browser/image_loader.h"
#include "extensions/browser/install_prefs_helper.h"
#include "extensions/browser/uninstall_reason.h"
#include "extensions/browser/unpacked_installer.h"
#include "extensions/common/api/extension_action/action_info.h"
#include "extensions/common/manifest_handlers/description_info.h"
#include "extensions/common/manifest_handlers/icons_handler.h"
#include "extensions/common/manifest_handlers/options_page_info.h"
#include "ui/gfx/image/image.h"

namespace env::addons {

using Reply = base::OnceCallback<void(base::DictValue)>;

inline base::DictValue Result(const std::string& error = {}) {
  base::DictValue out;
  out.Set("ok", error.empty());
  out.Set("extensions_version", 1);
  if (!error.empty()) {
    out.Set("error", error);
  }
  return out;
}

inline std::string Field(const base::DictValue& row, const char* key) {
  const auto* value = row.FindString(key);
  return value ? *value : std::string();
}

inline base::DictValue Describe(Profile* profile,
                                const extensions::Extension& extension) {
  using namespace extensions;
  auto* registry = ExtensionRegistry::Get(profile);
  auto* preferences = ExtensionPrefs::Get(profile);
  const auto& id = extension.id();
  const bool enabled = registry->enabled_extensions().GetByID(id);
  const bool disabled = registry->disabled_extensions().GetByID(id);
  const bool writable = CanModify(profile, extension);
  auto* policy = ExtensionSystem::Get(profile)->management_policy();
  const auto* action = ActionInfo::GetExtensionActionInfo(&extension);
  const bool unpacked = Manifest::IsUnpackedLocation(extension.location());
  base::DictValue row;
  row.Set("id", id);
  row.Set("name", extension.name());
  row.Set("version", extension.GetVersionForDisplay());
  row.Set("description", DescriptionInfo::GetDescription(extension));
  row.Set("source", Manifest::IsPolicyLocation(extension.location()) ? "policy" :
                    unpacked ? "unpacked" : extension.from_webstore() ? "store" : "installed");
  row.Set("updated", base::NumberToString(GetLastUpdateTime(preferences, id)
                                              .ToDeltaSinceWindowsEpoch().InMicroseconds()));
  row.Set("enabled", enabled);
  row.Set("status", enabled ? "enabled" : disabled ? "disabled" :
                    registry->terminated_extensions().GetByID(id) ? "terminated" : "blocked");
  row.Set("can_scope", writable);
  row.Set("can_disable", writable && enabled && !policy->MustRemainEnabled(&extension, nullptr));
  // Never acknowledge a permission increase, clear a block, or override policy.
  row.Set("can_enable", writable && disabled &&
      preferences->HasOnlyDisableReason(id, disable_reason::DISABLE_USER_ACTION) &&
      !policy->MustRemainDisabled(&extension, nullptr));
  row.Set("can_uninstall", writable && !policy->MustRemainInstalled(&extension, nullptr));
  row.Set("options", !OptionsPageInfo::GetOptionsPage(&extension).is_empty());
  row.Set("popup", action && !action->default_popup_url.is_empty());
  row.Set("has_icon", !IconsInfo::GetIconResource(
      &extension, 16, ExtensionIconSet::Match::kBigger).empty());
  row.Set("env_ids", ReadScope(profile, id));
  return row;
}

inline void ReadIcon(Profile* profile,
                     const extensions::Extension& extension,
                     Reply reply) {
  using namespace extensions;
  auto icon = IconsInfo::GetIconResource(&extension, 48, ExtensionIconSet::Match::kBigger);
  if (icon.empty()) {
    icon = IconsInfo::GetIconResource(&extension, 16, ExtensionIconSet::Match::kBigger);
  }
  auto* loader = ImageLoader::Get(profile);
  if (!loader || icon.empty()) {
    std::move(reply).Run(Result());
    return;
  }
  // Keep file IO and image decoding on Chrome's own image loader. Return
  // only a small raster, never a filesystem path or executable SVG.
  loader->LoadImageAsync(&extension, icon, gfx::Size(64, 64),
      base::BindOnce([](Reply done, const gfx::Image& image) {
        auto out = Result();
        if (!image.IsEmpty()) {
          const auto data = GetIconUrlFromImage(image).spec();
          if (data.starts_with("data:image/png;base64,") && data.size() <= 65536) {
            out.Set("icon", data);
          }
        }
        std::move(done).Run(std::move(out));
      }, std::move(reply)));
}

inline bool ShowManager(Profile* profile, const std::string& id) {
  auto* window = EnvManager::GetForProfile(profile)->EnsureMainWindow(false);
  auto* tabs = window ? window->GetTabStripModel() : nullptr;
  if (!tabs) {
    return false;
  }
  GURL target(id.empty() ? "chrome://extensions/" : "chrome://extensions/?id=" + id);
  for (int i = 0; i < tabs->count(); ++i) {
    auto* page = tabs->GetWebContentsAt(i);
    if (page && page->GetLastCommittedURL() == target) {
      tabs->ActivateTabAt(i);
      return true;
    }
  }
  NavigateParams params(window, target, ui::PAGE_TRANSITION_TYPED);
  params.disposition = WindowOpenDisposition::kNewForegroundTab;
  Navigate(&params);
  return !!params.navigated_or_inserted_contents;
}

inline void ShowPopup(Profile* profile, const extensions::Extension& item,
                      const std::string& env_id, Reply reply) {
  using namespace extensions;
  auto* manager = EnvManager::GetForProfile(profile);
  auto* window = manager->EnsureMainWindow(false);
  auto* tabs = window ? window->GetTabStripModel() : nullptr;
  auto* page = tabs ? tabs->GetActiveWebContents() : nullptr;
  auto* actions = ExtensionActionManager::Get(profile);
  auto* action = actions ? actions->GetExtensionAction(item) : nullptr;
  if (!page || !action || !manager->CanShowExtensionAction(page, env_id) ||
      !bluebean::AllowsPage(page, item.id())) {
    std::move(reply).Run(Result("active_environment_required"));
    return;
  }
  const int tab_id = ExtensionTabUtil::GetTabId(page);
  auto* container = ExtensionsContainer::From(*window);
  if (!container || !action->HasPopup(tab_id) ||
      !action->GetIsVisibleIgnoringDeclarative(tab_id)) {
    std::move(reply).Run(Result("popup_unavailable"));
    return;
  }
  auto callbacks = base::SplitOnceCallback(std::move(reply));
  if (!container->ShowToolbarActionPopupForAPICall(
          item.id(), base::BindOnce([](Reply done, ExtensionHost* host) {
            std::move(done).Run(Result(host ? "" : "popup_unavailable"));
          }, std::move(callbacks.first)))) {
    std::move(callbacks.second).Run(Result("popup_unavailable"));
  }
}

inline void Install(Profile* profile, const base::DictValue& request, Reply reply) {
  using namespace extensions;
  auto info = CreateProfileInfo(profile);
  if (!info.in_developer_mode || info.is_child_account ||
      ExtensionManagementFactory::GetForBrowserContext(profile)->BlocklistedByDefault()) {
    std::move(reply).Run(Result("developer_mode_required"));
    return;
  }
  const auto path = base::FilePath::FromUTF8Unsafe(Field(request, "path"));
  if (!path.IsAbsolute() || path.ReferencesParent() || path.IsNetwork()) {
    std::move(reply).Run(Result("invalid_directory"));
    return;
  }
  std::string extension_id;
  const std::string key = Field(request, "manifest_key");
  if (!key.empty()) {
    std::string bytes;
    if (!Extension::ParsePEMKeyBytes(key, &bytes) || bytes.empty()) {
      std::move(reply).Run(Result("invalid_manifest"));
      return;
    }
    extension_id = crx_file::id_util::GenerateId(bytes);
  } else {
    extension_id = crx_file::id_util::GenerateIdForPath(path);
  }
  auto* registry = ExtensionRegistry::Get(profile);
  if (registry->GetInstalledExtension(extension_id)) {
    std::move(reply).Run(Result("already_installed"));
    return;
  }
  for (const auto& item : registry->GenerateInstalledExtensionsSet()) {
    if (item->path() == path) {
      std::move(reply).Run(Result("already_installed"));
      return;
    }
  }
  // Preserve Chrome's unpacked manifest, policy and permission checks.
  auto installer = UnpackedInstaller::Create(profile);
  installer->set_be_noisy_on_failure(false);
  installer->set_completion_callback(base::BindOnce(
      [](Reply done, const Extension* item, const base::FilePath&,
         const std::u16string& error) {
        auto out = Result(item && error.empty() ? "" : "install_failed");
        if (item && error.empty()) {
          out.Set("id", item->id());
          out.Set("name", item->name());
          out.Set("version", item->GetVersionForDisplay());
        }
        std::move(done).Run(std::move(out));
      }, std::move(reply)));
  installer->Load(path);
}

inline void Handle(Profile* profile, const base::DictValue& request, Reply reply) {
  using namespace extensions;
  if (!profile || profile->IsOffTheRecord() || profile->ShutdownStarted() ||
      !ExtensionRegistry::Get(profile) || !ExtensionSystem::Get(profile) ||
      !ExtensionSystem::Get(profile)->management_policy() ||
      !ExtensionPrefs::Get(profile) || !ExtensionRegistrar::Get(profile)) {
    std::move(reply).Run(Result("not_ready"));
    return;
  }
  auto* registry = ExtensionRegistry::Get(profile);
  const std::string op = Field(request, "action");
  const std::string id = Field(request, "id");
  if (op == "list" || op == "developer") {
    const auto info = CreateProfileInfo(profile);
    const bool writable = !info.is_developer_mode_controlled_by_policy &&
                          !info.is_child_account && !profile->IsChild();
    if (op == "developer") {
      const auto desired = request.FindBool("enabled");
      if (!writable || !desired) {
        std::move(reply).Run(Result("protected"));
        return;
      }
      if (request.FindBool("previous") != info.in_developer_mode) {
        std::move(reply).Run(Result("stale"));
        return;
      }
      profile->GetPrefs()->SetBoolean(prefs::kExtensionsUIDeveloperMode, *desired);
      std::move(reply).Run(Result(CreateProfileInfo(profile).in_developer_mode == *desired ?
                                  "" : "protected"));
      return;
    }
    auto out = Result();
    base::ListValue items;
    for (const auto& extension : registry->GenerateInstalledExtensionsSet()) {
      if (IsVisible(*extension)) {
        items.Append(Describe(profile, *extension));
      }
    }
    out.Set("items", std::move(items));
    out.Set("developer", info.in_developer_mode);
    out.Set("can_developer", writable);
    out.Set("can_install", !info.is_child_account && !profile->IsChild() &&
        !ExtensionManagementFactory::GetForBrowserContext(profile)->BlocklistedByDefault());
    out.Set("envs", Environments(profile));
    out.Set("active_env", EnvManager::GetForProfile(profile)->active_env_id());
    std::move(reply).Run(std::move(out));
    return;
  }
  if (op == "manager") {
    std::move(reply).Run(Result(ShowManager(profile, {}) ? "" : "no_window"));
    return;
  }
  if (op == "install") {
    Install(profile, request, std::move(reply));
    return;
  }
  const auto* extension = registry->GetInstalledExtension(id);
  if (!extension || !IsVisible(*extension)) {
    std::move(reply).Run(Result("missing"));
    return;
  }
  if (op == "icon") {
    ReadIcon(profile, *extension, std::move(reply));
    return;
  }
  if (op == "details") {
    std::move(reply).Run(Result(ShowManager(profile, id) ? "" : "no_window"));
    return;
  }
  const auto state = Describe(profile, *extension);
  if (op == "options" && state.FindBool("enabled").value_or(false) &&
      state.FindBool("options").value_or(false)) {
    auto* window = EnvManager::GetForProfile(profile)->EnsureMainWindow(false);
    const bool ok = window && ExtensionTabUtil::OpenOptionsPage(extension, window);
    std::move(reply).Run(Result(ok ? "" : "no_window"));
    return;
  }
  if (op == "popup" && state.FindBool("enabled").value_or(false)) {
    ShowPopup(profile, *extension, Field(request, "env_id"), std::move(reply));
    return;
  }
  const auto* previous = request.FindDict("previous");
  if (!previous || state != *previous) {
    std::move(reply).Run(Result("stale"));
    return;
  }
  auto* registrar = ExtensionRegistrar::Get(profile);
  std::string error;
  if (op == "scope" && state.FindBool("can_scope").value_or(false) &&
      request.contains("env_ids")) {
    error = UpdateScope(profile, id, *state.Find("env_ids"), *request.Find("env_ids"));
  } else if (op == "enable" && state.FindBool("can_enable").value_or(false)) {
    registrar->EnableExtension(id);
    if (!registry->enabled_extensions().GetByID(id)) {
      error = "enable_failed";
    }
  } else if (op == "disable" && state.FindBool("can_disable").value_or(false)) {
    registrar->DisableExtension(id, {disable_reason::DISABLE_USER_ACTION});
    if (!registry->disabled_extensions().GetByID(id)) {
      error = "disable_failed";
    }
  } else if (op == "uninstall" && state.FindBool("can_uninstall").value_or(false)) {
    std::u16string message;
    if (!registrar->UninstallExtension(id, UNINSTALL_REASON_USER_INITIATED, &message) ||
        registry->GetInstalledExtension(id)) {
      error = "remove_failed";
    }
  } else {
    error = "protected";
  }
  std::move(reply).Run(Result(error));
}

}  // namespace env::addons
#endif  // CHROME_BROWSER_ENV_ADDON_MANAGEMENT_H_

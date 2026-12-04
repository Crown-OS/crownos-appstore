use std::collections::HashSet;

use crownos_apps_database::{App, Source, SourceKind};

use crate::source::PendingUpdate;

#[derive(Clone, Debug, Default, PartialEq)]
pub struct SourceState {
    /// `None` until the first probe answers.
    pub ready: Option<bool>,
    pub installed: HashSet<String>,
    /// Every package the source offers; `None` when it cannot list them.
    pub available: Option<HashSet<String>>,
    pub updates: Vec<PendingUpdate>,
}

#[derive(Clone, Debug, Default, PartialEq)]
pub struct SourceStates([SourceState; SourceKind::ALL.len()]);

impl SourceStates {
    pub fn get(&self, kind: SourceKind) -> &SourceState {
        &self.0[kind as usize]
    }

    pub fn get_mut(&mut self, kind: SourceKind) -> &mut SourceState {
        &mut self.0[kind as usize]
    }

    /// The source `app` is installed from, if any.
    pub fn installed_source<'app>(&self, app: &'app App) -> Option<&'app Source> {
        app.sources.iter().find(|source| {
            self.get(source.kind)
                .installed
                .contains(source.package.as_str())
        })
    }

    pub fn is_ready(&self, kind: SourceKind) -> bool {
        self.get(kind).ready == Some(true)
    }

    /// Whether `source` is ready and offers its package, so installing from it can work.
    pub fn can_install(&self, source: &Source) -> bool {
        let state = self.get(source.kind);
        state.ready == Some(true)
            && state
                .available
                .as_ref()
                .is_none_or(|packages| packages.contains(source.package.as_str()))
    }

    /// Index into `app.sources` of the source to preselect: the one it is
    /// installed from, else the first that can install it, else the first.
    pub fn preferred_source(&self, app: &App) -> usize {
        let position = |wanted: &dyn Fn(&Source) -> bool| app.sources.iter().position(wanted);
        self.installed_source(app)
            .and_then(|installed| position(&|source| source.kind == installed.kind))
            .or_else(|| position(&|source| self.can_install(source)))
            .unwrap_or_default()
    }

    pub fn update_count(&self) -> usize {
        self.0.iter().map(|state| state.updates.len()).sum()
    }
}

#[cfg(test)]
mod tests {
    use crownos_apps_database::{App, Category, PackageName, ThemeColor};

    use super::*;

    fn source(kind: SourceKind, package: &str) -> Source {
        Source {
            kind,
            package: PackageName::try_from(package).unwrap_or_else(|_| unreachable!()),
            classic: false,
        }
    }

    fn steam() -> App {
        App {
            id: "steam"
                .to_owned()
                .try_into()
                .unwrap_or_else(|_| unreachable!()),
            name: "Steam".into(),
            summary: String::new(),
            description: String::new(),
            category: Category::Games,
            theme_color: ThemeColor(0),
            icon: None,
            homepage: None,
            license: None,
            keywords: Vec::new(),
            sources: vec![
                source(SourceKind::Pacman, "steam"),
                source(SourceKind::Flatpak, "com.valvesoftware.Steam"),
            ],
        }
    }

    fn ready(states: &mut SourceStates, kind: SourceKind, available: Option<&[&str]>) {
        let state = states.get_mut(kind);
        state.ready = Some(true);
        state.available = available.map(|names| names.iter().map(|n| (*n).to_owned()).collect());
    }

    #[test]
    fn pacman_without_the_package_falls_through_to_flatpak() {
        let mut states = SourceStates::default();
        ready(&mut states, SourceKind::Pacman, Some(&["firefox"]));
        ready(&mut states, SourceKind::Flatpak, None);
        assert_eq!(states.preferred_source(&steam()), 1);
    }

    #[test]
    fn pacman_with_the_package_stays_first() {
        let mut states = SourceStates::default();
        ready(&mut states, SourceKind::Pacman, Some(&["steam"]));
        ready(&mut states, SourceKind::Flatpak, None);
        assert_eq!(states.preferred_source(&steam()), 0);
    }

    #[test]
    fn a_source_that_cannot_list_its_packages_counts_as_offering_them() {
        let mut states = SourceStates::default();
        ready(&mut states, SourceKind::Pacman, None);
        assert!(states.can_install(&source(SourceKind::Pacman, "steam")));
    }

    #[test]
    fn a_source_that_is_not_ready_cannot_install() {
        let mut states = SourceStates::default();
        states.get_mut(SourceKind::Pacman).ready = Some(false);
        assert!(!states.can_install(&source(SourceKind::Pacman, "steam")));
    }

    #[test]
    fn the_installed_source_wins_even_when_the_listing_lacks_it() {
        let mut states = SourceStates::default();
        ready(&mut states, SourceKind::Pacman, Some(&["firefox"]));
        ready(&mut states, SourceKind::Flatpak, None);
        states
            .get_mut(SourceKind::Flatpak)
            .installed
            .insert("com.valvesoftware.Steam".into());
        assert_eq!(states.preferred_source(&steam()), 1);
    }

    #[test]
    fn nothing_ready_selects_the_first_source() {
        assert_eq!(SourceStates::default().preferred_source(&steam()), 0);
    }
}

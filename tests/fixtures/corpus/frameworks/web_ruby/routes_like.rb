# The Rails routing DSL outside config/routes.rb: nothing is read.
class RoutesLike
  def draw
    get 'about', to: 'pages#about'
    resources :photos
    root 'pages#home'
    mount Blog::Engine, at: '/blog'
    match 'search', to: 'search#index', via: [:get]
    namespace :admin do
      get 'stats'
    end
  end
end

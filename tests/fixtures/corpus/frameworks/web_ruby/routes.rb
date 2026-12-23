Rails.application.routes.draw do
  root 'pages#home'
  get 'about', to: 'pages#about'
  post '/login' => 'sessions#create'
  match 'search', to: 'search#index', via: [:get, :post]
  match 'webhook', to: 'hooks#receive', via: :all
  mount Sidekiq::Web => '/sidekiq'
  mount Blog::Engine, at: '/blog'

  resources :photos
  resources :articles, only: [:index, :show]
  resource :profile
  resources :magazines do
    resources :ads
    get 'stats'
    member do
      get 'preview'
    end
    collection do
      get 'search'
    end
  end

  scope '/v1' do
    get 'status', to: 'status#show'
    resources :orders
  end
  scope module: 'legacy' do
    delete 'cache', to: 'cache#clear'
  end
  scope path: 'shop' do
    patch 'cart', to: 'carts#update'
  end
  namespace :admin do
    root to: 'dashboard#index'
    put 'settings', to: 'settings#update'
  end
end

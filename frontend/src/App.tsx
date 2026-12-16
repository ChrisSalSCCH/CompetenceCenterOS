import { useEffect } from 'react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { BrowserRouter, Navigate, Route, Routes } from 'react-router'
import { toast } from 'sonner'
import './app.css'
import { Toaster } from '@/components/ui/sonner'
import { AuthProvider, useAuth } from '@/contexts/AuthContext'
import { SessionProvider, useSession } from '@/contexts/SessionContext'
import { setApiErrorReporter } from '@/lib/api'
import { AppShell } from '@/components/AppShell'
import { LoadingBlock } from '@/components/kit'
import Login from '@/pages/Login'
import Dashboard from '@/pages/Dashboard'
import Organization from '@/pages/Organization'
import CircleDetail from '@/pages/CircleDetail'
import RoleDetail from '@/pages/RoleDetail'
import MyRoles from '@/pages/MyRoles'
import ElectionDetail from '@/pages/ElectionDetail'
import People from '@/pages/People'
import PersonDetail from '@/pages/PersonDetail'
import Governance from '@/pages/Governance'
import ProposalDetail from '@/pages/ProposalDetail'
import ProposalNew from '@/pages/ProposalNew'
import Meetings from '@/pages/Meetings'
import MeetingDetail from '@/pages/MeetingDetail'
import Work from '@/pages/Work'
import Goals from '@/pages/Goals'
import Assistant from '@/pages/Assistant'
import Admin from '@/pages/Admin'
import SearchPage from '@/pages/SearchPage'
import Portfolio from '@/pages/Portfolio'
import ProjectDetail from '@/pages/ProjectDetail'
import ProjectKnowledge from '@/pages/ProjectKnowledge'
import Catalog from '@/pages/Catalog'
import References from '@/pages/References'
import CrmDashboard from '@/pages/crm/CrmDashboard'
import CrmOrganizations from '@/pages/crm/CrmOrganizations'
import CrmOrganizationDetail from '@/pages/crm/CrmOrganizationDetail'
import CrmContacts from '@/pages/crm/CrmContacts'
import CrmRelationships from '@/pages/crm/CrmRelationships'
import SalesPipeline from '@/pages/sales/SalesPipeline'
import OpportunityDetail from '@/pages/sales/OpportunityDetail'
import ProposalsList from '@/pages/sales/ProposalsList'
import SalesProposalDetail from '@/pages/sales/ProposalDetail'
import { NdaDetail, NdaList } from '@/pages/sales/NdaPages'
import { ContractDetail, ContractList } from '@/pages/sales/ContractPages'
import SalesSettings from '@/pages/sales/SalesSettings'
import Cockpit from '@/pages/management/Cockpit'
import Forecast from '@/pages/management/Forecast'
import Analytics from '@/pages/management/Analytics'
import DataQuality from '@/pages/management/DataQuality'

const queryClient = new QueryClient({
  defaultOptions: {
    queries: { staleTime: 20 * 1000, retry: 0, refetchOnWindowFocus: false },
    mutations: { retry: false },
  },
})

function Gate() {
  const { user, loading } = useAuth()
  const { loading: sessionLoading } = useSession()

  if (loading || (user && sessionLoading)) {
    return (
      <div className="mx-auto max-w-md p-12">
        <LoadingBlock rows={3} />
      </div>
    )
  }
  if (!user) return <Login />
  return (
    <Routes>
      <Route element={<AppShell />}>
        <Route index element={<Dashboard />} />
        <Route path="organization" element={<Organization />} />
        <Route path="organization/circles/:id" element={<CircleDetail />} />
        <Route path="organization/roles/:id" element={<RoleDetail />} />
        <Route path="organization/elections/:id" element={<ElectionDetail />} />
        <Route path="my-roles" element={<MyRoles />} />
        <Route path="people" element={<People />} />
        <Route path="people/:id" element={<PersonDetail />} />
        <Route path="governance" element={<Governance />} />
        <Route path="governance/proposals/new" element={<ProposalNew />} />
        <Route path="governance/proposals/:id" element={<ProposalDetail />} />
        <Route path="meetings" element={<Meetings />} />
        <Route path="meetings/:id" element={<MeetingDetail />} />
        <Route path="work" element={<Work />} />
        <Route path="projects" element={<Portfolio />} />
        <Route path="projects/customer" element={<Portfolio fixed="customer" />} />
        <Route path="projects/internal" element={<Portfolio fixed="internal" />} />
        <Route path="projects/knowledge" element={<ProjectKnowledge />} />
        <Route path="projects/catalog" element={<Catalog />} />
        <Route path="projects/references" element={<References />} />
        <Route path="projects/:id" element={<ProjectDetail />} />
        <Route path="crm" element={<CrmDashboard />} />
        <Route path="crm/organizations" element={<CrmOrganizations />} />
        <Route path="crm/organizations/:id" element={<CrmOrganizationDetail />} />
        <Route path="crm/contacts" element={<CrmContacts />} />
        <Route path="crm/relationships" element={<CrmRelationships />} />
        <Route path="crm/opportunities" element={<Navigate to="/sales" replace />} />
        <Route path="crm/quotes" element={<Navigate to="/sales/proposals" replace />} />
        <Route path="crm/contracts" element={<Navigate to="/sales/contracts" replace />} />
        <Route path="sales" element={<SalesPipeline />} />
        <Route path="sales/opportunities/:id" element={<OpportunityDetail />} />
        <Route path="sales/proposals" element={<ProposalsList />} />
        <Route path="sales/proposals/:id" element={<SalesProposalDetail />} />
        <Route path="sales/ndas" element={<NdaList />} />
        <Route path="sales/ndas/:id" element={<NdaDetail />} />
        <Route path="sales/contracts" element={<ContractList />} />
        <Route path="sales/contracts/:id" element={<ContractDetail />} />
        <Route path="sales/settings" element={<SalesSettings />} />
        <Route path="management" element={<Cockpit />} />
        <Route path="management/forecast" element={<Forecast />} />
        <Route path="management/analytics" element={<Analytics />} />
        <Route path="management/data-quality" element={<DataQuality />} />
        <Route path="goals" element={<Goals />} />
        <Route path="assistant" element={<Assistant />} />
        <Route path="admin" element={<Admin />} />
        <Route path="search" element={<SearchPage />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  )
}

export default function App() {
  useEffect(() => {
    setApiErrorReporter((err) => {
      if (err.status !== 401) toast.error(err.message)
    })
    return () => setApiErrorReporter(null)
  }, [])

  return (
    <QueryClientProvider client={queryClient}>
      <AuthProvider>
        <SessionProvider>
          <BrowserRouter>
            <Gate />
          </BrowserRouter>
          <Toaster richColors position="bottom-right" />
        </SessionProvider>
      </AuthProvider>
    </QueryClientProvider>
  )
}

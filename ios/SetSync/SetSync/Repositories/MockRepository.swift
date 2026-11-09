struct MockRepository: SetSyncRepository {
    func festivals() async throws -> [Festival] {
        [Festival(id: "00000000-0000-0000-0000-00000000000a", name: "Electric Forest — fictional sample", location: "Demo forest", startDate: "2026-11-12", endDate: "2026-11-13")]
    }
    func performances(festivalID: String) async throws -> [Performance] {
        [Performance(id: "00000000-0000-0000-0000-000000000028", festivalId: festivalID, artistId: "00000000-0000-0000-0000-00000000001e", stageId: "00000000-0000-0000-0000-000000000014", startTime: "2026-11-12T14:00:00+00:00", endTime: "2026-11-12T15:00:00+00:00")]
    }
    func groups() async throws -> [Group] {
        [Group(id: "00000000-0000-0000-0000-000000000032", name: "Forest Crew", festivalId: "00000000-0000-0000-0000-00000000000a", creatorId: "00000000-0000-0000-0000-000000000001", createdAt: "2026-11-12T12:00:00+00:00")]
    }
    func schedules(groupID: String) async throws -> [Schedule] { [] }
}
